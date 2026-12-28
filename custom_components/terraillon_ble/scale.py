"""Bluetooth session with the scale.

Each time the scale wakes up (it advertises), Home Assistant connects to it:
- pairing (once, scale in pairing mode): the scale sends 0xA0 + a 4-byte
  password, which is stored, and the host answers 0x21 + an id;
- then: the scale sends 0xA1 + a challenge, the host answers
  0x20 + (challenge XOR password), 0x02 + the current time and 0x22; the scale
  then sends its stored weighings on 0x8A21.
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import math
import struct
import time

from bleak.backends.device import BLEDevice
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval

from .const import (
    CHAR_APPEND,
    CHAR_DOWNLOAD,
    CHAR_MEASUREMENT,
    CHAR_UPLOAD,
    CMD_BROADCAST_ID,
    CMD_ENABLE_DISCONNECT,
    CMD_RESULT,
    CMD_UTC,
    CONF_LOG_WEIGHT,
    CONF_PASSWORD,
    DOMAIN,
    EVENT_MEASUREMENT,
    ISSUE_NO_WEIGHINGS,
    ISSUE_PAIRING_REQUEST,
    SIGNAL_MEASUREMENT,
    TIMESTAMP_OFFSET,
    UPLOAD_CHALLENGE,
    UPLOAD_PASSWORD,
    UPLOAD_PROFILE_ECHO,
    no_weighings_issue_id,
    pairing_issue_id,
)

_LOGGER = logging.getLogger(__name__)

SESSION_TIMEOUT = 30  # s, longest connection
DISCONNECT_TIMEOUT = 5  # s, upper bound when closing a BLE connection
COOLDOWN = 20  # s without a new attempt after a session
MAX_COOLDOWN = 300  # s, upper bound for exponential backoff on failures
MAX_FRAME_BYTES = 32  # longest BLE indication payload accepted
MAX_CHALLENGES = 5  # distinct 0xA1 challenges answered per session
MAX_MEASUREMENTS = 200  # distinct measurement frames stored per session
MAX_EMPTY_SESSIONS = 3  # answered sessions in a row without a weighing before warning
MIN_EXPONENT = -6  # smallest accepted base-10 exponent in weight encoding
MAX_EXPONENT = 3  # largest accepted base-10 exponent in weight encoding
MIN_WEIGHT_KG = 0.0  # exclusive lower bound for plausible scale readings
MAX_WEIGHT_KG = 500.0  # inclusive upper bound for plausible scale readings
MAX_TIMESTAMP_FUTURE_DRIFT = timedelta(days=1)
POLL_INTERVAL = timedelta(seconds=2)
FRESH = 5  # s: an advertisement newer than this means the scale is awake
_REDACTED_OPCODES = frozenset({UPLOAD_PASSWORD, CMD_RESULT})
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


def _format_address(address: str) -> str:
    """Mask the last 4 characters (excluding ':'/'-' separators) of an address."""
    chars = list(address)
    remaining = 4
    for idx in range(len(chars) - 1, -1, -1):
        if chars[idx] in (":", "-"):
            continue
        chars[idx] = "*"
        remaining -= 1
        if remaining == 0:
            break
    return "".join(chars)


def _format_frame(data: bytes) -> str:
    """Format a command frame for debug logging, masking secret payloads."""
    if data and data[0] in _REDACTED_OPCODES:
        return f"{data[:1].hex()} <redacted, {len(data) - 1} bytes>"
    return data.hex()


def _format_weighing_frame(data: bytes, *, log_weight: bool) -> str:
    """Format a weighing or append frame for debug logging."""
    if log_weight:
        return data.hex()
    return f"<redacted, {len(data)} bytes>"


@dataclass
class Measurement:
    weight: float
    timestamp: datetime | None
    raw: str


def _base10_float(data: bytes, offset: int) -> float | None:
    if offset < 0 or len(data) < offset + 4:
        return None
    mantissa = int.from_bytes(data[offset : offset + 3], "little")
    exponent = struct.unpack_from("b", data, offset + 3)[0]
    if not (MIN_EXPONENT <= exponent <= MAX_EXPONENT):
        return None
    value = float(round(mantissa * 10**exponent, 3))
    if not math.isfinite(value):
        return None
    return value


def parse_measurement(data: bytes) -> Measurement | None:
    """Byte 0 = flags (bit 0: timestamp), 1-4 = weight, 5-8 = timestamp.

    Rejects malformed frames and out-of-range weights. Undecodable or
    out-of-range timestamps (before 2010-01-01 UTC or more than
    MAX_TIMESTAMP_FUTURE_DRIFT in the future) are ignored (timestamp=None) so
    a forged future date cannot force ``latest=True`` during publishing.
    """
    if len(data) < 5:
        return None
    flags = data[0]
    weight = _base10_float(data, 1)
    if weight is None or not (MIN_WEIGHT_KG < weight <= MAX_WEIGHT_KG):
        return None
    ts: datetime | None = None
    if flags & 0x01 and len(data) >= 9:
        seconds = struct.unpack_from("<i", data, 5)[0]
        if seconds >= 0:
            try:
                candidate = datetime.fromtimestamp(
                    TIMESTAMP_OFFSET + seconds, tz=timezone.utc
                )
            except (OverflowError, OSError, ValueError):
                candidate = None
            if (
                candidate is not None
                and candidate <= datetime.now(timezone.utc) + MAX_TIMESTAMP_FUTURE_DRIFT
            ):
                ts = candidate
    return Measurement(weight, ts, data.hex())


def password_from_address(address: str) -> int | None:
    """First four bytes of a MAC address, reversed (AA:BB:CC:DD:EE:FF -> dd cc bb aa).

    This is what a Web Coach One handed out when paired. Returns None when the
    address does not start with four colon-separated 2-digit hexadecimal bytes
    (for example, a CoreBluetooth UUID on macOS).
    """
    parts = address.split(":")
    if len(parts) < 4:
        return None
    first_four = parts[:4]
    if any(
        len(part) != 2 or any(ch not in _HEX_DIGITS for ch in part)
        for part in first_four
    ):
        return None
    return int.from_bytes(
        bytes(int(first_four[3 - i], 16) for i in range(4)), "little"
    )


class TerraillonScale:
    """One scale."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.address: str = entry.data[CONF_ADDRESS]
        self._log_address: str = _format_address(self.address)
        self._busy = False
        self._stopped = False
        self._session_timeout: asyncio.Timeout | None = None
        self._last_session: float | None = None
        self._cooldown: float = COOLDOWN
        self._pending_password: int | None = None
        self._missing_password_logged = False
        self._empty_sessions = 0

    @property
    def _log_weight(self) -> bool:
        """Return whether weighing and append frames may be logged in debug logs."""
        return bool(self.entry.options.get(CONF_LOG_WEIGHT, False))

    @property
    def password(self) -> int:
        """Password handed out in pairing mode (0xA0), else derived from the address."""
        if (stored := self.entry.data.get(CONF_PASSWORD)) is not None:
            return stored & 0xFFFFFFFF
        if (derived := password_from_address(self.address)) is not None:
            return derived
        if not self._missing_password_logged:
            self._missing_password_logged = True
            _LOGGER.warning(
                "%s: cannot derive default password from address; "
                "pair the scale (0xA0) to store a password",
                self._log_address,
            )
        return 0

    @property
    def has_pending_password(self) -> bool:
        """Return whether a new pairing password is awaiting user confirmation."""
        return self._pending_password is not None

    @callback
    def async_accept_pending_password(self) -> bool:
        """Persist the pending pairing password and close the repair issue."""
        if self._pending_password is None:
            return False
        password = self._pending_password
        self._pending_password = None
        self.hass.config_entries.async_update_entry(
            self.entry, data={**self.entry.data, CONF_PASSWORD: password}
        )
        ir.async_delete_issue(self.hass, DOMAIN, pairing_issue_id(self.entry.entry_id))
        self._async_clear_empty_sessions()
        _LOGGER.info("%s: accepted new pairing password", self._log_address)
        return True

    @callback
    def async_reject_pending_password(self) -> bool:
        """Discard the pending pairing password and close the repair issue."""
        if self._pending_password is None:
            return False
        self._pending_password = None
        ir.async_delete_issue(self.hass, DOMAIN, pairing_issue_id(self.entry.entry_id))
        _LOGGER.info("%s: rejected new pairing password", self._log_address)
        return True

    @callback
    def async_clear_pending_pairing(self) -> None:
        """Clear any pending pairing state and remove its repair issue."""
        self._pending_password = None
        ir.async_delete_issue(self.hass, DOMAIN, pairing_issue_id(self.entry.entry_id))

    @callback
    def _async_clear_empty_sessions(self) -> None:
        """The password works or has just changed: start counting again."""
        self._empty_sessions = 0
        ir.async_delete_issue(
            self.hass, DOMAIN, no_weighings_issue_id(self.entry.entry_id)
        )

    @callback
    def _async_count_empty_session(self) -> None:
        """Suggest pairing again when the scale keeps ignoring our answers.

        With a wrong password the scale reports no error, it just sends nothing.
        """
        self._empty_sessions += 1
        if self._empty_sessions != MAX_EMPTY_SESSIONS:
            return
        _LOGGER.warning(
            "%s: no weighing received in %d sessions in a row; "
            "the stored password may be wrong, pair the scale again",
            self._log_address,
            MAX_EMPTY_SESSIONS,
        )
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            no_weighings_issue_id(self.entry.entry_id),
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_NO_WEIGHINGS,
            translation_placeholders={"name": self.entry.title},
        )

    @callback
    def _async_request_pairing_confirmation(self, password: int) -> None:
        """Hold a new pairing password in memory and notify via Repairs."""
        issue_id = pairing_issue_id(self.entry.entry_id)
        issue_exists = (
            ir.async_get(self.hass).async_get_issue(DOMAIN, issue_id) is not None
        )
        if self._pending_password == password and issue_exists:
            return
        self._pending_password = password
        _LOGGER.warning(
            "%s: new pairing request received while already paired; "
            "confirm or reject it in Repairs",
            self._log_address,
        )
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_PAIRING_REQUEST,
            translation_placeholders={
                "name": self.entry.title,
                "address": self.address,
            },
            data={"entry_id": self.entry.entry_id},
        )

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        self._stopped = False
        # Home Assistant only calls a Bluetooth callback again when the
        # advertisement content changes, and the scale's never does. So the
        # time of the last advertisement seen by each adapter is polled too.
        unsub_cb = bluetooth.async_register_callback(
            self.hass,
            self._async_on_advertisement,
            bluetooth.BluetoothCallbackMatcher(address=self.address, connectable=True),
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
        unsub_poll = async_track_time_interval(self.hass, self._async_poll, POLL_INTERVAL)

        @callback
        def unsub() -> None:
            self._stopped = True
            unsub_cb()
            unsub_poll()
            self.async_clear_pending_pairing()
            self._async_clear_empty_sessions()

        return unsub

    def _last_seen(self) -> float | None:
        last = None
        for scanner in bluetooth.async_current_scanners(self.hass):
            ts = scanner.discovered_device_timestamps.get(self.address)
            if ts is not None and (last is None or ts > last):
                last = ts
        return last

    @callback
    def _async_poll(self, _now=None) -> None:
        if (last := self._last_seen()) is None or time.monotonic() - last > FRESH:
            return
        device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if device is not None:
            self._async_maybe_connect(device)

    @callback
    def _async_on_advertisement(
        self,
        service_info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        self._async_maybe_connect(service_info.device)

    @callback
    def _async_maybe_connect(self, device: BLEDevice) -> None:
        if (
            self._stopped
            or self._busy
            or (
                self._last_session is not None
                and time.monotonic() - self._last_session < self._cooldown
            )
        ):
            return
        self._busy = True
        self.entry.async_create_background_task(
            self.hass, self._async_session(device), "terraillon_ble_session"
        )

    async def _async_session(self, device: BLEDevice) -> None:
        try:
            async with asyncio.timeout(SESSION_TIMEOUT) as session_timeout:
                self._session_timeout = session_timeout
                await self._async_talk(device)
        except TimeoutError:
            self._cooldown = min(self._cooldown * 2, MAX_COOLDOWN)
            _LOGGER.debug(
                "%s: session ended (timeout); next cooldown %ss",
                self._log_address,
                self._cooldown,
            )
        except Exception as err:  # noqa: BLE001
            self._cooldown = min(self._cooldown * 2, MAX_COOLDOWN)
            _LOGGER.warning(
                "%s: Bluetooth session failed: %r; next cooldown %ss",
                self._log_address,
                err,
                self._cooldown,
            )
        else:
            self._cooldown = COOLDOWN
        finally:
            self._session_timeout = None
            self._busy = False
            self._last_session = time.monotonic()

    async def _async_talk(self, device: BLEDevice) -> None:
        disconnected = asyncio.Event()
        measurements: list[Measurement] = []
        answered: set[int] = set()
        seen: set[bytes] = set()
        finished = False
        broadcast_id_sent = False
        pairing = False
        finish_task: asyncio.Task[None] | None = None
        challenge_limit_logged = False
        measurement_limit_logged = False

        _LOGGER.debug("%s: connecting", self._log_address)
        client = await establish_connection(
            BleakClientWithServiceCache,
            device,
            device.name or self.address,
            disconnected_callback=lambda _c: disconnected.set(),
        )
        cancelled = False
        try:
            if _LOGGER.isEnabledFor(logging.DEBUG):
                for service in client.services:
                    for char in service.characteristics:
                        _LOGGER.debug(
                            "%s: service %s characteristic %s %s",
                            self._log_address, service.uuid, char.uuid, char.properties,
                        )

            async def write(opcode: int, value: int) -> None:
                payload = bytes([opcode]) + (value & 0xFFFFFFFF).to_bytes(4, "little")
                _LOGGER.debug("%s: sent %s", self._log_address, _format_frame(payload))
                await client.write_gatt_char(CHAR_DOWNLOAD, payload, response=True)

            async def finish() -> None:
                nonlocal finished
                if finished or self._stopped or not client.is_connected:
                    return
                finished = True
                _LOGGER.debug("%s: sent 22", self._log_address)
                await client.write_gatt_char(
                    CHAR_DOWNLOAD, bytes([CMD_ENABLE_DISCONNECT]), response=True
                )

            async def finish_later() -> None:
                await asyncio.sleep(1.5)
                try:
                    await finish()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("%s: could not send 22: %r", self._log_address, err)

            async def on_upload(_char, data: bytearray) -> None:
                nonlocal broadcast_id_sent, pairing, finish_task, challenge_limit_logged
                if self._stopped:
                    return
                if len(data) > MAX_FRAME_BYTES:
                    _LOGGER.debug(
                        "%s: ignoring oversized command frame (%d bytes)",
                        self._log_address,
                        len(data),
                    )
                    return
                data = bytes(data)
                _LOGGER.debug(
                    "%s: received (command) %s", self._log_address, _format_frame(data)
                )
                if not data:
                    return
                try:
                    if data[0] == UPLOAD_PASSWORD and len(data) >= 5:
                        pairing = True
                        password = struct.unpack_from("<I", data, 1)[0]
                        stored = self.entry.data.get(CONF_PASSWORD)
                        if stored is None:
                            _LOGGER.info(
                                "%s: paired, password received", self._log_address
                            )
                            self.hass.config_entries.async_update_entry(
                                self.entry,
                                data={**self.entry.data, CONF_PASSWORD: password},
                            )
                            self._async_clear_empty_sessions()
                            broadcast_id_sent = True
                            await write(CMD_BROADCAST_ID, 0)
                        elif password == stored:
                            self._async_clear_empty_sessions()
                            if not broadcast_id_sent:
                                broadcast_id_sent = True
                                await write(CMD_BROADCAST_ID, 0)
                        else:
                            self._async_request_pairing_confirmation(password)
                    elif data[0] == UPLOAD_CHALLENGE and len(data) >= 5:
                        challenge = struct.unpack_from("<I", data, 1)[0]
                        # The scale repeats its challenge: answer it once.
                        if challenge in answered:
                            return
                        if len(answered) >= MAX_CHALLENGES:
                            if not challenge_limit_logged:
                                challenge_limit_logged = True
                                _LOGGER.warning(
                                    "%s: challenge limit (%d) reached; ignoring further challenges",
                                    self._log_address,
                                    MAX_CHALLENGES,
                                )
                            return
                        answered.add(challenge)
                        await write(CMD_RESULT, challenge ^ self.password)
                        await write(CMD_UTC, int(time.time()) - TIMESTAMP_OFFSET)
                        # Stored weighings only flow after 0x22, sent on the 0xC0
                        # echo or after 1.5 s without one.
                        if not finished and finish_task is None:
                            finish_task = self.entry.async_create_background_task(
                                self.hass, finish_later(), "terraillon_ble_finish"
                            )
                    elif data[0] == UPLOAD_PROFILE_ECHO:
                        await finish()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug(
                        "%s: GATT write failed handling command %02x: %r",
                        self._log_address,
                        data[0],
                        err,
                    )
                    if not client.is_connected:
                        disconnected.set()

            def on_measurement(_char, data: bytearray) -> None:
                nonlocal measurement_limit_logged
                if len(data) > MAX_FRAME_BYTES:
                    _LOGGER.debug(
                        "%s: ignoring oversized weighing frame (%d bytes)",
                        self._log_address,
                        len(data),
                    )
                    return
                data = bytes(data)
                # Every indication arrives twice.
                if data in seen:
                    return
                if len(seen) >= MAX_MEASUREMENTS:
                    if not measurement_limit_logged:
                        measurement_limit_logged = True
                        _LOGGER.warning(
                            "%s: measurement limit (%d) reached; ignoring further weighings",
                            self._log_address,
                            MAX_MEASUREMENTS,
                        )
                    return
                seen.add(data)
                _LOGGER.debug(
                    "%s: received (weighing) %s",
                    self._log_address,
                    _format_weighing_frame(data, log_weight=self._log_weight),
                )
                if (m := parse_measurement(data)) is not None:
                    measurements.append(m)

            def on_append(_char, data: bytearray) -> None:
                if len(data) > MAX_FRAME_BYTES:
                    _LOGGER.debug(
                        "%s: ignoring oversized append frame (%d bytes)",
                        self._log_address,
                        len(data),
                    )
                    return
                data_bytes = bytes(data)
                _LOGGER.debug(
                    "%s: received (append) %s",
                    self._log_address,
                    _format_weighing_frame(data_bytes, log_weight=self._log_weight),
                )

            await client.start_notify(CHAR_MEASUREMENT, on_measurement)
            try:
                await client.start_notify(CHAR_APPEND, on_append)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("%s: no 8a22 subscription: %r", self._log_address, err)
            await client.start_notify(CHAR_UPLOAD, on_upload)
            await disconnected.wait()
        except asyncio.CancelledError:
            cancelled = True
            raise
        finally:
            if finish_task is not None and not finish_task.done():
                finish_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await finish_task
            if client.is_connected:
                try:
                    async with asyncio.timeout(DISCONNECT_TIMEOUT):
                        await client.disconnect()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("%s: disconnect failed: %r", self._log_address, err)
            timed_out = (
                self._session_timeout is not None and self._session_timeout.expired()
            )
            if not self._stopped and (not cancelled or timed_out):
                if seen:
                    self._async_clear_empty_sessions()
                elif answered and not pairing:
                    self._async_count_empty_session()
                self._publish(measurements)

    @callback
    def _publish(self, measurements: list[Measurement]) -> None:
        if self._stopped or not measurements:
            return
        # The scale may send several stored weighings: the newest one counts.
        measurements.sort(
            key=lambda m: m.timestamp or datetime.min.replace(tzinfo=timezone.utc)
        )
        latest = measurements[-1]
        for m in measurements:
            self.hass.bus.async_fire(
                EVENT_MEASUREMENT,
                {
                    "address": self.address,
                    "weight": m.weight,
                    "timestamp": m.timestamp.isoformat() if m.timestamp else None,
                    "latest": m is latest,
                    "raw": m.raw,
                },
            )
        async_dispatcher_send(self.hass, SIGNAL_MEASUREMENT.format(self.address), latest)
