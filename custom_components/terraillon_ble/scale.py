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
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import struct
import time

from bleak.backends.device import BLEDevice
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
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
    CONF_PASSWORD,
    EVENT_MEASUREMENT,
    SIGNAL_MEASUREMENT,
    TIMESTAMP_OFFSET,
    UPLOAD_CHALLENGE,
    UPLOAD_PASSWORD,
    UPLOAD_PROFILE_ECHO,
)
from .history import WeighingHistory

_LOGGER = logging.getLogger(__name__)

SESSION_TIMEOUT = 30  # s, longest connection
COOLDOWN = 20  # s without a new attempt after a session
POLL_INTERVAL = timedelta(seconds=2)
FRESH = 5  # s: an advertisement newer than this means the scale is awake


@dataclass
class Measurement:
    weight: float
    timestamp: datetime | None
    raw: str


def _base10_float(data: bytes, offset: int) -> float:
    mantissa = int.from_bytes(data[offset : offset + 3], "little")
    exponent = struct.unpack_from("b", data, offset + 3)[0]
    return round(mantissa * 10**exponent, 3)


def parse_measurement(data: bytes) -> Measurement | None:
    """Byte 0 = flags (bit 0: timestamp), 1-4 = weight, 5-8 = timestamp."""
    if len(data) < 5:
        return None
    flags = data[0]
    weight = _base10_float(data, 1)
    ts = None
    if flags & 0x01 and len(data) >= 9:
        seconds = struct.unpack_from("<i", data, 5)[0]
        ts = datetime.fromtimestamp(TIMESTAMP_OFFSET + seconds, tz=timezone.utc)
    return Measurement(weight, ts, data.hex())


def password_from_address(address: str) -> int:
    """First four bytes of the address, reversed (AA:BB:CC:DD:EE:FF -> dd cc bb aa).

    This is what a Web Coach One handed out when paired.
    """
    parts = address.split(":")
    return int.from_bytes(bytes(int(parts[3 - i], 16) for i in range(4)), "little")


class TerraillonScale:
    """One scale."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, history: WeighingHistory) -> None:
        self.hass = hass
        self.entry = entry
        self.history = history
        self.address: str = entry.data[CONF_ADDRESS]
        self._busy = False
        self._last_session = 0.0

    @property
    def password(self) -> int:
        """Password handed out in pairing mode (0xA0), else derived from the address."""
        if (stored := self.entry.data.get(CONF_PASSWORD)) is not None:
            return stored & 0xFFFFFFFF
        return password_from_address(self.address)

    @callback
    def async_start(self) -> CALLBACK_TYPE:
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
            unsub_cb()
            unsub_poll()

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
        if self._busy or time.monotonic() - self._last_session < COOLDOWN:
            return
        self._busy = True
        self.entry.async_create_background_task(
            self.hass, self._async_session(device), "terraillon_ble_session"
        )

    async def _async_session(self, device: BLEDevice) -> None:
        try:
            async with asyncio.timeout(SESSION_TIMEOUT):
                await self._async_talk(device)
        except TimeoutError:
            _LOGGER.debug("%s: session ended (timeout)", self.address)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("%s: Bluetooth session failed: %r", self.address, err)
        finally:
            self._busy = False
            self._last_session = time.monotonic()

    async def _async_talk(self, device: BLEDevice) -> None:
        disconnected = asyncio.Event()
        measurements: list[Measurement] = []
        answered: set[int] = set()
        seen: set[bytes] = set()
        finished = False

        _LOGGER.debug("%s: connecting", self.address)
        client = await establish_connection(
            BleakClientWithServiceCache,
            device,
            device.name or self.address,
            disconnected_callback=lambda _c: disconnected.set(),
        )
        try:
            if _LOGGER.isEnabledFor(logging.DEBUG):
                for service in client.services:
                    for char in service.characteristics:
                        _LOGGER.debug(
                            "%s: service %s characteristic %s %s",
                            self.address, service.uuid, char.uuid, char.properties,
                        )

            async def write(opcode: int, value: int) -> None:
                payload = bytes([opcode]) + (value & 0xFFFFFFFF).to_bytes(4, "little")
                _LOGGER.debug("%s: sent %s", self.address, payload.hex())
                await client.write_gatt_char(CHAR_DOWNLOAD, payload, response=True)

            async def finish() -> None:
                nonlocal finished
                if finished or not client.is_connected:
                    return
                finished = True
                _LOGGER.debug("%s: sent 22", self.address)
                await client.write_gatt_char(
                    CHAR_DOWNLOAD, bytes([CMD_ENABLE_DISCONNECT]), response=True
                )

            async def finish_later() -> None:
                await asyncio.sleep(1.5)
                try:
                    await finish()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("%s: could not send 22: %r", self.address, err)

            async def on_upload(_char, data: bytearray) -> None:
                data = bytes(data)
                _LOGGER.debug("%s: received (command) %s", self.address, data.hex())
                if not data:
                    return
                if data[0] == UPLOAD_PASSWORD and len(data) >= 5:
                    password = struct.unpack_from("<I", data, 1)[0]
                    if password == self.entry.data.get(CONF_PASSWORD):
                        return
                    _LOGGER.info("%s: paired, password received", self.address)
                    self.hass.config_entries.async_update_entry(
                        self.entry, data={**self.entry.data, CONF_PASSWORD: password}
                    )
                    await write(CMD_BROADCAST_ID, 0)
                elif data[0] == UPLOAD_CHALLENGE and len(data) >= 5:
                    challenge = struct.unpack_from("<I", data, 1)[0]
                    # The scale repeats its challenge: answer it once.
                    if challenge in answered:
                        return
                    answered.add(challenge)
                    await write(CMD_RESULT, challenge ^ self.password)
                    await write(CMD_UTC, int(time.time()) - TIMESTAMP_OFFSET)
                    # Stored weighings only flow after 0x22, sent on the 0xC0
                    # echo or after 1.5 s without one.
                    self.hass.async_create_background_task(
                        finish_later(), "terraillon_ble_finish"
                    )
                elif data[0] == UPLOAD_PROFILE_ECHO:
                    await finish()

            def on_measurement(_char, data: bytearray) -> None:
                data = bytes(data)
                # Every indication arrives twice.
                if data in seen:
                    return
                seen.add(data)
                _LOGGER.debug("%s: received (weighing) %s", self.address, data.hex())
                if (m := parse_measurement(data)) is not None:
                    measurements.append(m)

            def on_append(_char, data: bytearray) -> None:
                _LOGGER.debug("%s: received (append) %s", self.address, bytes(data).hex())

            await client.start_notify(CHAR_MEASUREMENT, on_measurement)
            try:
                await client.start_notify(CHAR_APPEND, on_append)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("%s: no 8a22 subscription: %r", self.address, err)
            await client.start_notify(CHAR_UPLOAD, on_upload)
            await disconnected.wait()
        finally:
            if client.is_connected:
                await client.disconnect()
            self._publish(measurements)

    @callback
    def _publish(self, measurements: list[Measurement]) -> None:
        if not measurements:
            return
        # The scale may send several stored weighings: the newest one counts.
        # Oldest first, so that each one helps to recognize the next.
        measurements.sort(
            key=lambda m: m.timestamp or datetime.min.replace(tzinfo=timezone.utc)
        )
        latest = measurements[-1]
        for m in measurements:
            weighing = self.history.async_add(self.address, m.weight, m.timestamp, m.raw)
            self.hass.bus.async_fire(
                EVENT_MEASUREMENT,
                {
                    "address": self.address,
                    "weight": m.weight,
                    "timestamp": m.timestamp.isoformat() if m.timestamp else None,
                    "latest": m is latest,
                    "raw": m.raw,
                    "weighing_id": weighing.id if weighing else None,
                    "person": self.history.people.get(weighing.person_id) if weighing else None,
                },
            )
        async_dispatcher_send(self.hass, SIGNAL_MEASUREMENT.format(self.address), latest)
