import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import random
import struct
from unittest.mock import MagicMock, patch

import pytest
from bleak.exc import BleakError
from homeassistant.components.repairs import DOMAIN as REPAIRS_DOMAIN, repairs_flow_manager
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
)

from custom_components.terraillon_ble.config_flow import TerraillonConfigFlow
from custom_components.terraillon_ble.const import (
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
    TIMESTAMP_OFFSET,
    UPLOAD_CHALLENGE,
    UPLOAD_PASSWORD,
    UPLOAD_PROFILE_ECHO,
    no_weighings_issue_id,
    pairing_issue_id,
)
from custom_components.terraillon_ble.scale import (
    COOLDOWN,
    MAX_CHALLENGES,
    MAX_COOLDOWN,
    MAX_EMPTY_SESSIONS,
    MAX_EXPONENT,
    MAX_FRAME_BYTES,
    MAX_MEASUREMENTS,
    MAX_TIMESTAMP_FUTURE_DRIFT,
    MAX_WEIGHT_KG,
    MIN_EXPONENT,
    MIN_WEIGHT_KG,
    Measurement,
    _base10_float,
    _format_address,
    _format_frame,
    _format_weighing_frame,
    parse_measurement,
    password_from_address,
)

ADDRESS = "AA:BB:CC:DD:EE:FF"
MASKED_ADDRESS = "AA:BB:CC:DD:**:**"


async def setup(
    hass,
    *,
    password: int | None = None,
    options: dict | None = None,
    address: str = ADDRESS,
):
    data = {"address": address}
    if password is not None:
        data[CONF_PASSWORD] = password
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Bathroom scale",
        unique_id=address,
        data=data,
        options=options or {},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def run_session(
    hass,
    entry,
    frames: list[bytes] = (),
    *,
    measurements: list[bytes] = (),
    appends: list[bytes] = (),
) -> list[tuple[str, bytes]]:
    """Run a single BLE session feeding GATT indications and return GATT writes."""
    callbacks = {}
    writes: list[tuple[str, bytes]] = []

    class FakeClient:
        services = []
        is_connected = True

        async def start_notify(self, char, cb):
            callbacks[char] = cb

        async def write_gatt_char(self, char, data, response=True):
            writes.append((char, bytes(data)))

        async def disconnect(self):
            self.is_connected = False

    async def fake_establish_connection(_cls, _device, _name, disconnected_callback):
        client = FakeClient()

        async def run_protocol():
            while CHAR_UPLOAD not in callbacks:
                await hass.async_block_till_done()
            on_upload = callbacks[CHAR_UPLOAD]
            on_measurement = callbacks[CHAR_MEASUREMENT]
            on_append = callbacks[CHAR_APPEND]
            for frame in frames:
                await on_upload(None, bytearray(frame))
            for frame in measurements:
                on_measurement(None, bytearray(frame))
            for frame in appends:
                on_append(None, bytearray(frame))
            disconnected_callback(client)

        hass.async_create_task(run_protocol())
        return client

    device = MagicMock()
    device.name = "01266000000000"

    with patch(
        "custom_components.terraillon_ble.scale.establish_connection",
        side_effect=fake_establish_connection,
    ):
        await entry.runtime_data._async_talk(device)

    return writes


def make_measurement_frame(weight_kg: float, seconds: int) -> bytes:
    """Build a valid 9-byte measurement frame (flags=0x01, weight, timestamp)."""
    mantissa = round(weight_kg * 100)
    return (
        bytes([0x01])
        + mantissa.to_bytes(3, "little")
        + struct.pack("<bi", -2, seconds)
    )


def at(day):
    return datetime(2026, 1, day, 8, tzinfo=timezone.utc)


@pytest.mark.parametrize(("language", "name"), [("en", "Weight"), ("fr", "Poids")])
async def test_entity_ids_are_in_english(hass, language, name):
    hass.config.language = language
    await setup(hass)
    assert set(hass.states.async_entity_ids("sensor")) == {
        "sensor.bathroom_scale_weight",
        "sensor.bathroom_scale_last_weighing",
    }
    assert hass.states.get("sensor.bathroom_scale_weight").name == f"Bathroom scale {name}"


async def test_stored_weighings(hass):
    entry = await setup(hass)
    events = async_capture_events(hass, EVENT_MEASUREMENT)
    entry.runtime_data._publish(
        [Measurement(61, at(3), "c"), Measurement(60, at(1), "a"), Measurement(80, at(2), "b")]
    )
    await hass.async_block_till_done()
    assert [(e.data["raw"], e.data["latest"]) for e in events] == [
        ("a", False), ("b", False), ("c", True),
    ]
    assert events[0].data["address"] == ADDRESS
    assert events[0].data["timestamp"] == at(1).isoformat()
    assert hass.states.get("sensor.bathroom_scale_weight").state == "61"
    assert hass.states.get("sensor.bathroom_scale_last_weighing").state == at(3).isoformat()


@pytest.mark.parametrize(
    ("frame", "expected"),
    [
        (bytes([UPLOAD_PASSWORD, 0x11, 0x22, 0x33, 0x44]), "a0 <redacted, 4 bytes>"),
        (bytes([CMD_RESULT, 0xDE, 0xAD, 0xBE, 0xEF]), "20 <redacted, 4 bytes>"),
        (bytes([UPLOAD_PASSWORD]), "a0 <redacted, 0 bytes>"),
        (bytes([UPLOAD_CHALLENGE, 0x01, 0x02, 0x03, 0x04]), "a101020304"),
        (bytes([CMD_BROADCAST_ID, 0x00, 0x00, 0x00, 0x00]), "2100000000"),
        (bytes([CMD_UTC, 0xAA, 0xBB, 0xCC, 0xDD]), "02aabbccdd"),
        (bytes([UPLOAD_PROFILE_ECHO, 0x01]), "c001"),
        (b"", ""),
    ],
)
def test_format_frame_redacts_secrets(frame, expected):
    assert _format_frame(frame) == expected


def _component_logs(caplog) -> str:
    """Return messages logged by custom_components.terraillon_ble."""
    return "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("custom_components.terraillon_ble")
    )


async def test_session_debug_logs_mask_password_and_answer(hass, caplog):
    entry = await setup(hass)
    password = 0x11223344
    challenge = 0x55667788
    answer = challenge ^ password
    password_hex = struct.pack("<I", password).hex()
    challenge_hex = struct.pack("<I", challenge).hex()
    answer_hex = struct.pack("<I", answer).hex()

    callbacks = {}
    writes: list[tuple[str, bytes]] = []

    class FakeClient:
        services = []
        is_connected = True

        async def start_notify(self, char, cb):
            callbacks[char] = cb

        async def write_gatt_char(self, char, data, response=True):
            writes.append((char, bytes(data)))

        async def disconnect(self):
            self.is_connected = False

    async def fake_establish_connection(_cls, _device, _name, disconnected_callback):
        client = FakeClient()

        async def run_protocol():
            while CHAR_UPLOAD not in callbacks:
                await hass.async_block_till_done()
            on_upload = callbacks[CHAR_UPLOAD]
            await on_upload(None, bytearray(struct.pack("<BI", UPLOAD_PASSWORD, password)))
            await on_upload(None, bytearray(struct.pack("<BI", UPLOAD_CHALLENGE, challenge)))
            await on_upload(None, bytearray([UPLOAD_PROFILE_ECHO, 0x01]))
            disconnected_callback(client)

        hass.async_create_task(run_protocol())
        return client

    device = MagicMock()
    device.name = "01266000000000"

    with (
        caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble.scale"),
        patch(
            "custom_components.terraillon_ble.scale.establish_connection",
            side_effect=fake_establish_connection,
        ),
    ):
        await entry.runtime_data._async_talk(device)

    assert entry.data[CONF_PASSWORD] == password
    assert writes[0] == (CHAR_DOWNLOAD, struct.pack("<BI", CMD_BROADCAST_ID, 0))
    assert writes[1] == (CHAR_DOWNLOAD, struct.pack("<BI", CMD_RESULT, answer))
    assert writes[2][0] == CHAR_DOWNLOAD and writes[2][1][0] == CMD_UTC
    assert writes[3] == (CHAR_DOWNLOAD, bytes([CMD_ENABLE_DISCONNECT]))

    log_text = _component_logs(caplog)
    assert password_hex not in log_text
    assert answer_hex not in log_text
    assert ADDRESS not in log_text
    assert "EE:FF" not in log_text
    assert f"{MASKED_ADDRESS}: received (command) a0 <redacted, 4 bytes>" in log_text
    assert f"{MASKED_ADDRESS}: sent 20 <redacted, 4 bytes>" in log_text
    assert f"{MASKED_ADDRESS}: received (command) a1{challenge_hex}" in log_text
    assert f"{MASKED_ADDRESS}: sent 2100000000" in log_text
    assert f"{MASKED_ADDRESS}: received (command) c001" in log_text
    assert f"{MASKED_ADDRESS}: sent 22" in log_text


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("AA:BB:CC:DD:EE:FF", "AA:BB:CC:DD:**:**"),
        ("aa:bb:cc:dd:ee:ff", "aa:bb:cc:dd:**:**"),
        ("AA-BB-CC-DD-EE-FF", "AA-BB-CC-DD-**-**"),
        (
            "12345678-1234-5678-9abc-def012345678",
            "12345678-1234-5678-9abc-def01234****",
        ),
        ("AABBCCDDEEFF", "AABBCCDD****"),
        ("1234", "****"),
        ("12:34", "**:**"),
        ("12", "**"),
        ("A:B", "*:*"),
        ("", ""),
    ],
)
def test_format_address_masks_last_four_chars(address, expected):
    assert _format_address(address) == expected


def test_format_weighing_frame():
    frame = b"\x01\x02\x03\x04\x05"
    assert _format_weighing_frame(frame, log_weight=False) == "<redacted, 5 bytes>"
    assert _format_weighing_frame(frame, log_weight=True) == "0102030405"


async def test_session_logs_never_contain_last_four_mac_chars(hass, caplog):
    unique_addr = "11:22:33:44:9E:7F"
    masked_addr = "11:22:33:44:**:**"
    entry = await setup(hass, password=0x11223344, address=unique_addr)
    events = async_capture_events(hass, EVENT_MEASUREMENT)

    service = MagicMock()
    service.uuid = "00007802-0000-1000-8000-00805f9b34fb"
    char = MagicMock()
    char.uuid = CHAR_MEASUREMENT
    char.properties = ["indicate"]
    service.characteristics = [char]

    callbacks = {}

    class FakeClient:
        services = [service]
        is_connected = True

        async def start_notify(self, char_uuid, cb):
            if char_uuid == CHAR_APPEND:
                raise RuntimeError("no 8a22")
            callbacks[char_uuid] = cb

        async def write_gatt_char(self, _char, _data, response=True):
            return None

        async def disconnect(self):
            self.is_connected = False

    async def fake_establish_connection(_cls, _device, _name, disconnected_callback):
        client = FakeClient()

        async def run_protocol():
            while CHAR_UPLOAD not in callbacks:
                await hass.async_block_till_done()
            await callbacks[CHAR_UPLOAD](
                None, bytearray(struct.pack("<BI", UPLOAD_PASSWORD, 0x55667788))
            )
            await callbacks[CHAR_UPLOAD](
                None, bytearray(struct.pack("<BI", UPLOAD_CHALLENGE, 0x01020304))
            )
            await callbacks[CHAR_UPLOAD](None, bytearray([UPLOAD_PROFILE_ECHO, 0x01]))
            callbacks[CHAR_MEASUREMENT](
                None, bytearray(make_measurement_frame(70.5, 1000))
            )
            callbacks[CHAR_MEASUREMENT](None, bytearray(b"\x00" * (MAX_FRAME_BYTES + 1)))
            disconnected_callback(client)

        hass.async_create_task(run_protocol())
        return client

    device = MagicMock()
    device.name = "01266000000000"

    with (
        caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble"),
        patch(
            "custom_components.terraillon_ble.scale.establish_connection",
            side_effect=fake_establish_connection,
        ),
    ):
        await entry.runtime_data._async_talk(device)
        entry.runtime_data.async_reject_pending_password()

        with patch.object(
            entry.runtime_data, "_async_talk", side_effect=TimeoutError()
        ):
            await entry.runtime_data._async_session(device)

        with patch.object(
            entry.runtime_data, "_async_talk", side_effect=RuntimeError("boom")
        ):
            await entry.runtime_data._async_session(device)

    await hass.async_block_till_done()

    log_text = _component_logs(caplog)
    assert masked_addr in log_text
    assert unique_addr not in log_text
    assert "9E:7F" not in log_text
    assert "9E" not in log_text
    assert "7F" not in log_text
    assert "9e" not in log_text
    assert "7f" not in log_text

    # Unmasked address is preserved for runtime / events / entity unique IDs.
    assert entry.runtime_data.address == unique_addr
    assert len(events) == 1
    assert events[0].data["address"] == unique_addr


async def test_weighing_and_append_frames_redacted_by_default(hass, caplog):
    entry = await setup(hass, password=0x11223344)
    events = async_capture_events(hass, EVENT_MEASUREMENT)

    weighing_frame = make_measurement_frame(72.4, 12345)
    append_frame = b"\xab\xcd\xef\x12"

    with caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble.scale"):
        await run_session(
            hass,
            entry,
            measurements=[weighing_frame],
            appends=[append_frame],
        )
        await hass.async_block_till_done()

    log_text = _component_logs(caplog)
    assert weighing_frame.hex() not in log_text
    assert append_frame.hex() not in log_text
    assert ADDRESS not in log_text
    assert (
        f"{MASKED_ADDRESS}: received (weighing) <redacted, {len(weighing_frame)} bytes>"
        in log_text
    )
    assert (
        f"{MASKED_ADDRESS}: received (append) <redacted, {len(append_frame)} bytes>"
        in log_text
    )

    # Measurement is still decoded and published normally.
    assert len(events) == 1
    assert events[0].data["weight"] == 72.4
    assert events[0].data["raw"] == weighing_frame.hex()


async def test_weighing_and_append_frames_logged_when_option_enabled(hass, caplog):
    entry = await setup(hass, options={CONF_LOG_WEIGHT: True})
    password = 0x11223344
    challenge = 0x55667788
    answer = challenge ^ password
    password_hex = struct.pack("<I", password).hex()
    answer_hex = struct.pack("<I", answer).hex()
    weighing_frame = make_measurement_frame(72.4, 12345)
    append_frame = b"\xab\xcd\xef\x12"

    with caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble.scale"):
        await run_session(
            hass,
            entry,
            frames=[
                struct.pack("<BI", UPLOAD_PASSWORD, password),
                struct.pack("<BI", UPLOAD_CHALLENGE, challenge),
                bytes([UPLOAD_PROFILE_ECHO, 0x01]),
            ],
            measurements=[weighing_frame],
            appends=[append_frame],
        )
        await hass.async_block_till_done()

    log_text = _component_logs(caplog)
    # Weighing and append frames are logged in hex when explicitly opted in.
    assert f"{MASKED_ADDRESS}: received (weighing) {weighing_frame.hex()}" in log_text
    assert f"{MASKED_ADDRESS}: received (append) {append_frame.hex()}" in log_text
    # Secrets (0xA0 / 0x20) and last 4 MAC chars remain redacted.
    assert password_hex not in log_text
    assert answer_hex not in log_text
    assert ADDRESS not in log_text
    assert "EE:FF" not in log_text
    assert f"{MASKED_ADDRESS}: received (command) a0 <redacted, 4 bytes>" in log_text
    assert f"{MASKED_ADDRESS}: sent 20 <redacted, 4 bytes>" in log_text


async def test_options_flow_defaults_to_false_and_toggles_dynamically(hass, caplog):
    entry = await setup(hass, password=0x11223344)
    assert entry.options.get(CONF_LOG_WEIGHT, False) is False

    # Open options flow: default must be False.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    assert result["data_schema"]({}) == {CONF_LOG_WEIGHT: False}

    # Enable log_weight -> True.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={CONF_LOG_WEIGHT: True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_LOG_WEIGHT: True}

    # Takes effect immediately without reloading the entry.
    weighing_frame = make_measurement_frame(71.2, 23456)
    with caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble.scale"):
        caplog.clear()
        await run_session(hass, entry, measurements=[weighing_frame])
    assert (
        f"{MASKED_ADDRESS}: received (weighing) {weighing_frame.hex()}"
        in _component_logs(caplog)
    )

    # Re-open options flow: default must reflect current True value, then disable.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["data_schema"]({}) == {CONF_LOG_WEIGHT: True}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={CONF_LOG_WEIGHT: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_LOG_WEIGHT: False}

    # Immediately redacted again.
    with caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble.scale"):
        caplog.clear()
        await run_session(hass, entry, measurements=[weighing_frame])
    component_log = _component_logs(caplog)
    assert weighing_frame.hex() not in component_log
    assert (
        f"{MASKED_ADDRESS}: received (weighing) <redacted, {len(weighing_frame)} bytes>"
        in component_log
    )


def _assert_no_password_leak(password: int, *texts: object) -> None:
    le_hex = struct.pack("<I", password).hex()
    be_hex = struct.pack(">I", password).hex()
    dec = str(password)
    for text in texts:
        rendered = str(text)
        assert le_hex not in rendered.lower()
        assert be_hex not in rendered.lower()
        assert dec not in rendered


async def test_initial_pairing_stores_password_once_per_session(hass):
    entry = await setup(hass)
    password = 0x12345678
    frame = struct.pack("<BI", UPLOAD_PASSWORD, password)

    with patch.object(
        hass.config_entries,
        "async_update_entry",
        wraps=hass.config_entries.async_update_entry,
    ) as update_spy:
        writes = await run_session(hass, entry, [frame, frame])

    assert entry.data[CONF_PASSWORD] == password
    assert update_spy.call_count == 1
    assert writes == [(CHAR_DOWNLOAD, struct.pack("<BI", CMD_BROADCAST_ID, 0))]
    assert not entry.runtime_data.has_pending_password
    assert ir.async_get(hass).async_get_issue(DOMAIN, pairing_issue_id(entry.entry_id)) is None


async def test_already_paired_same_password_sends_broadcast_id_once_per_session(hass):
    stored = 0x11223344
    entry = await setup(hass, password=stored)
    frame = struct.pack("<BI", UPLOAD_PASSWORD, stored)

    with patch.object(
        hass.config_entries,
        "async_update_entry",
        wraps=hass.config_entries.async_update_entry,
    ) as update_spy:
        writes = await run_session(hass, entry, [frame, frame])

    assert entry.data[CONF_PASSWORD] == stored
    assert update_spy.call_count == 0
    assert writes == [(CHAR_DOWNLOAD, struct.pack("<BI", CMD_BROADCAST_ID, 0))]
    assert not entry.runtime_data.has_pending_password
    assert ir.async_get(hass).async_get_issue(DOMAIN, pairing_issue_id(entry.entry_id)) is None


async def test_already_paired_different_password_creates_repair_without_overwriting(
    hass, caplog
):
    stored = 0x11223344
    proposed = 0x89ABCDEF
    entry = await setup(hass, password=stored)

    with caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble"):
        writes = await run_session(
            hass, entry, [struct.pack("<BI", UPLOAD_PASSWORD, proposed)]
        )

    assert entry.data[CONF_PASSWORD] == stored
    assert writes == []
    assert entry.runtime_data.has_pending_password

    issue_id = pairing_issue_id(entry.entry_id)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.is_fixable is True
    assert issue.is_persistent is False
    assert issue.severity == ir.IssueSeverity.WARNING
    assert issue.translation_key == ISSUE_PAIRING_REQUEST
    assert issue.translation_placeholders == {
        "name": entry.title,
        "address": ADDRESS,
    }
    assert issue.data == {"entry_id": entry.entry_id}

    _assert_no_password_leak(
        proposed,
        caplog.text,
        issue.issue_id,
        issue.data,
        issue.translation_placeholders,
    )


async def test_repair_flow_accept_updates_password_and_closes_issue(hass, caplog):
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    stored = 0x11223344
    proposed = 0xCAFEBABE
    entry = await setup(hass, password=stored)

    with caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble"):
        await run_session(hass, entry, [struct.pack("<BI", UPLOAD_PASSWORD, proposed)])

        issue_id = pairing_issue_id(entry.entry_id)
        flow_manager = repairs_flow_manager(hass)
        assert flow_manager is not None

        result = await flow_manager.async_init(DOMAIN, context={"issue_id": issue_id})
        assert result["type"] is FlowResultType.MENU
        assert result["step_id"] == "init"
        assert result["menu_options"] == ["accept", "reject"]
        assert result["description_placeholders"] == {
            "name": entry.title,
            "address": ADDRESS,
        }

        result = await flow_manager.async_configure(
            result["flow_id"], {"next_step_id": "accept"}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY

    assert entry.data[CONF_PASSWORD] == proposed
    assert entry.runtime_data.password == proposed
    assert not entry.runtime_data.has_pending_password
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    _assert_no_password_leak(proposed, caplog.text, result)


async def test_repair_flow_reject_keeps_old_password_and_closes_issue(hass, caplog):
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    stored = 0x11223344
    proposed = 0xDEADBEEF
    entry = await setup(hass, password=stored)

    with caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble"):
        await run_session(hass, entry, [struct.pack("<BI", UPLOAD_PASSWORD, proposed)])

        issue_id = pairing_issue_id(entry.entry_id)
        flow_manager = repairs_flow_manager(hass)
        assert flow_manager is not None

        result = await flow_manager.async_init(DOMAIN, context={"issue_id": issue_id})
        assert result["type"] is FlowResultType.MENU
        assert result["menu_options"] == ["accept", "reject"]

        result = await flow_manager.async_configure(
            result["flow_id"], {"next_step_id": "reject"}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY

    assert entry.data[CONF_PASSWORD] == stored
    assert entry.runtime_data.password == stored
    assert not entry.runtime_data.has_pending_password
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    _assert_no_password_leak(proposed, caplog.text, result)


async def test_repeated_and_multiple_unexpected_passwords_keep_single_issue(hass, caplog):
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    stored = 0x11223344
    proposed_a = 0x22334455
    proposed_b = 0x33445566
    entry = await setup(hass, password=stored)

    with caplog.at_level(logging.WARNING, logger="custom_components.terraillon_ble"):
        caplog.clear()
        writes = await run_session(
            hass,
            entry,
            [
                struct.pack("<BI", UPLOAD_PASSWORD, proposed_a),
                struct.pack("<BI", UPLOAD_PASSWORD, proposed_a),
                struct.pack("<BI", UPLOAD_PASSWORD, proposed_b),
            ],
        )

    assert entry.data[CONF_PASSWORD] == stored
    assert writes == []
    # Only two warnings: duplicate proposed_a does not re-log, proposed_b updates pending.
    warnings = [
        r
        for r in caplog.records
        if r.name == "custom_components.terraillon_ble.scale"
        and r.levelno == logging.WARNING
    ]
    assert len(warnings) == 2
    _assert_no_password_leak(proposed_a, caplog.text)
    _assert_no_password_leak(proposed_b, caplog.text)

    issue_reg = ir.async_get(hass)
    domain_issues = [
        issue for (dom, _), issue in issue_reg.issues.items() if dom == DOMAIN
    ]
    assert len(domain_issues) == 1

    flow_manager = repairs_flow_manager(hass)
    result = await flow_manager.async_init(
        DOMAIN, context={"issue_id": pairing_issue_id(entry.entry_id)}
    )
    result = await flow_manager.async_configure(
        result["flow_id"], {"next_step_id": "accept"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.data[CONF_PASSWORD] == proposed_b


async def test_initial_pairing_followed_by_different_password_in_same_session(hass):
    entry = await setup(hass)
    first = 0x11111111
    second = 0x22222222

    writes = await run_session(
        hass,
        entry,
        [
            struct.pack("<BI", UPLOAD_PASSWORD, first),
            struct.pack("<BI", UPLOAD_PASSWORD, second),
        ],
    )

    assert entry.data[CONF_PASSWORD] == first
    assert writes == [(CHAR_DOWNLOAD, struct.pack("<BI", CMD_BROADCAST_ID, 0))]
    assert entry.runtime_data.has_pending_password
    assert ir.async_get(hass).async_get_issue(DOMAIN, pairing_issue_id(entry.entry_id)) is not None


async def test_zero_stored_password_is_treated_as_already_paired(hass):
    entry = await setup(hass, password=0)
    proposed = 0x00000001

    writes = await run_session(
        hass, entry, [struct.pack("<BI", UPLOAD_PASSWORD, proposed)]
    )

    assert entry.data[CONF_PASSWORD] == 0
    assert writes == []
    assert entry.runtime_data.has_pending_password
    assert ir.async_get(hass).async_get_issue(DOMAIN, pairing_issue_id(entry.entry_id)) is not None


async def test_unload_and_remove_clean_up_repair_issue(hass):
    entry = await setup(hass, password=0x11223344)
    issue_id = pairing_issue_id(entry.entry_id)

    await run_session(hass, entry, [struct.pack("<BI", UPLOAD_PASSWORD, 0x55667788)])
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None

    # Recreate an orphaned issue while unloaded and ensure entry removal deletes it too.
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=True,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_PAIRING_REQUEST,
        translation_placeholders={"name": entry.title, "address": ADDRESS},
        data={"entry_id": entry.entry_id},
    )
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_repair_flow_aborts_and_cleans_issue_when_no_pending_password(hass):
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    entry = await setup(hass, password=0x11223344)
    issue_id = pairing_issue_id(entry.entry_id)

    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=True,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_PAIRING_REQUEST,
        translation_placeholders={"name": entry.title, "address": ADDRESS},
        data={"entry_id": entry.entry_id},
    )

    flow_manager = repairs_flow_manager(hass)
    result = await flow_manager.async_init(DOMAIN, context={"issue_id": issue_id})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_pending_pairing"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


CHALLENGE = struct.pack("<BI", UPLOAD_CHALLENGE, 0x55667788)


def _no_weighings_issue(hass, entry):
    return ir.async_get(hass).async_get_issue(
        DOMAIN, no_weighings_issue_id(entry.entry_id)
    )


async def _run_empty_sessions(hass, entry, count=MAX_EMPTY_SESSIONS):
    for _ in range(count):
        await run_session(hass, entry, [CHALLENGE])


async def test_empty_sessions_create_issue_and_warn_once(hass, caplog):
    entry = await setup(hass, password=1)
    await _run_empty_sessions(hass, entry, MAX_EMPTY_SESSIONS - 1)
    assert _no_weighings_issue(hass, entry) is None

    await _run_empty_sessions(hass, entry, 3)
    issue = _no_weighings_issue(hass, entry)
    assert issue is not None
    assert issue.is_fixable is False
    assert issue.translation_key == ISSUE_NO_WEIGHINGS
    logs = _component_logs(caplog)
    assert logs.count("pair the scale again") == 1
    assert ADDRESS not in logs


async def test_weighing_resets_count_and_closes_issue(hass):
    entry = await setup(hass, password=1)
    weighing = make_measurement_frame(70, 500_000_000)
    await _run_empty_sessions(hass, entry, MAX_EMPTY_SESSIONS - 1)
    await run_session(hass, entry, [CHALLENGE], measurements=[weighing])
    await _run_empty_sessions(hass, entry, MAX_EMPTY_SESSIONS - 1)
    assert _no_weighings_issue(hass, entry) is None

    await _run_empty_sessions(hass, entry, 1)
    assert _no_weighings_issue(hass, entry) is not None
    await run_session(hass, entry, [CHALLENGE], measurements=[weighing])
    assert _no_weighings_issue(hass, entry) is None


async def test_sessions_without_challenge_are_not_counted(hass):
    entry = await setup(hass, password=1)
    for _ in range(MAX_EMPTY_SESSIONS + 1):
        await run_session(hass, entry)
    assert _no_weighings_issue(hass, entry) is None


@pytest.mark.parametrize("stored", [None, 0x11223344])
async def test_pairing_closes_no_weighings_issue(hass, stored):
    entry = await setup(hass, password=stored)
    await _run_empty_sessions(hass, entry)
    assert _no_weighings_issue(hass, entry) is not None
    pairing = struct.pack("<BI", UPLOAD_PASSWORD, 0x11223344)
    await run_session(hass, entry, [pairing, CHALLENGE])
    assert _no_weighings_issue(hass, entry) is None


@pytest.mark.parametrize("accept", [True, False])
async def test_different_password_closes_no_weighings_issue_only_when_accepted(
    hass, accept
):
    entry = await setup(hass, password=1)
    await _run_empty_sessions(hass, entry)
    await run_session(hass, entry, [struct.pack("<BI", UPLOAD_PASSWORD, 0x11223344)])
    assert _no_weighings_issue(hass, entry) is not None
    scale = entry.runtime_data
    if accept:
        assert scale.async_accept_pending_password()
    else:
        assert scale.async_reject_pending_password()
    assert (_no_weighings_issue(hass, entry) is None) is accept


async def test_unload_closes_no_weighings_issue(hass):
    entry = await setup(hass, password=1)
    await _run_empty_sessions(hass, entry)
    assert _no_weighings_issue(hass, entry) is not None
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert _no_weighings_issue(hass, entry) is None


def test_translation_files_match_hassfest_issues_schema():
    base = Path(__file__).resolve().parents[1] / "custom_components" / "terraillon_ble"
    files = [
        base / "strings.json",
        base / "translations" / "en.json",
        base / "translations" / "fr.json",
    ]
    parsed = [json.loads(path.read_text(encoding="utf-8")) for path in files]

    for doc in parsed:
        no_weighings = doc["issues"][ISSUE_NO_WEIGHINGS]
        assert set(no_weighings) == {"title", "description"}
        assert "{name}" in no_weighings["title"]

        issue = doc["issues"][ISSUE_PAIRING_REQUEST]
        assert "title" in issue
        assert "description" not in issue
        init_step = issue["fix_flow"]["step"]["init"]
        assert "{name}" in issue["title"]
        assert "{name}" in init_step["title"]
        assert "{name}" in init_step["description"]
        assert "{address}" in init_step["description"]
        assert set(init_step["menu_options"]) == {"accept", "reject"}
        assert "no_pending_pairing" in issue["fix_flow"]["abort"]

        options_init = doc["options"]["step"]["init"]
        assert CONF_LOG_WEIGHT in options_init["data"]
        assert set(options_init.get("data_description", {})) <= set(options_init["data"])

    strings_doc, en_doc, fr_doc = parsed
    assert strings_doc["options"]["step"]["init"]["data"][CONF_LOG_WEIGHT] == "Show weight in logs"
    assert en_doc["options"]["step"]["init"]["data"][CONF_LOG_WEIGHT] == "Show weight in logs"
    assert fr_doc["options"]["step"]["init"]["data"][CONF_LOG_WEIGHT] == "Afficher le poids dans les logs"


async def test_oversized_frames_are_ignored_without_logging_payload(hass, caplog):
    entry = await setup(hass, password=0x11223344)
    events = async_capture_events(hass, EVENT_MEASUREMENT)

    marker = b"\xde\xad\xbe\xef"
    oversized_pad = marker * ((MAX_FRAME_BYTES // len(marker)) + 2)
    oversized_password = struct.pack("<BI", UPLOAD_PASSWORD, 0x99887766) + oversized_pad
    oversized_challenge = struct.pack("<BI", UPLOAD_CHALLENGE, 0x12345678) + oversized_pad
    oversized_echo = bytes([UPLOAD_PROFILE_ECHO]) + oversized_pad
    oversized_measurement = make_measurement_frame(72.5, 100) + oversized_pad
    oversized_append = b"\x01" + oversized_pad

    assert len(oversized_password) > MAX_FRAME_BYTES
    assert len(oversized_measurement) > MAX_FRAME_BYTES
    assert len(oversized_append) > MAX_FRAME_BYTES

    with caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble.scale"):
        writes = await run_session(
            hass,
            entry,
            [oversized_password, oversized_challenge, oversized_echo],
            measurements=[oversized_measurement],
            appends=[oversized_append],
        )
        await hass.async_block_till_done()

    assert writes == []
    assert events == []
    assert not entry.runtime_data.has_pending_password
    assert marker.hex() not in caplog.text
    assert f"ignoring oversized command frame ({len(oversized_password)} bytes)" in caplog.text
    assert f"ignoring oversized weighing frame ({len(oversized_measurement)} bytes)" in caplog.text
    assert f"ignoring oversized append frame ({len(oversized_append)} bytes)" in caplog.text


async def test_challenge_limit_caps_responses_and_warns_once(hass, caplog):
    entry = await setup(hass, password=0x11223344)
    frames = [
        struct.pack("<BI", UPLOAD_CHALLENGE, i) for i in range(1, MAX_CHALLENGES + 4)
    ]
    # Duplicate an already answered challenge before exceeding the cap.
    frames.insert(1, frames[0])

    with caplog.at_level(logging.WARNING, logger="custom_components.terraillon_ble.scale"):
        caplog.clear()
        writes = await run_session(hass, entry, frames)

    # Each answered challenge writes CMD_RESULT + CMD_UTC; finish_later is cancelled on disconnect.
    assert len(writes) == 2 * MAX_CHALLENGES
    assert [w[1][0] for w in writes] == [CMD_RESULT, CMD_UTC] * MAX_CHALLENGES

    warnings = [
        r
        for r in caplog.records
        if r.name == "custom_components.terraillon_ble.scale"
        and r.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert f"challenge limit ({MAX_CHALLENGES})" in warnings[0].message


async def test_finish_later_task_is_deduplicated_and_cancelled_on_session_end(hass):
    entry = await setup(hass, password=0x11223344)
    created_tasks: list[asyncio.Task] = []
    real_create = entry.async_create_background_task

    def spy_create(hass_arg, target, name, eager_start=True):
        task = real_create(hass_arg, target, name, eager_start=eager_start)
        if name == "terraillon_ble_finish":
            created_tasks.append(task)
        return task

    challenges = [struct.pack("<BI", UPLOAD_CHALLENGE, i) for i in range(1, 4)]
    with patch.object(entry, "async_create_background_task", side_effect=spy_create):
        writes = await run_session(hass, entry, challenges)

    assert len(created_tasks) == 1
    assert created_tasks[0].cancelled()
    assert all(data != bytes([CMD_ENABLE_DISCONNECT]) for _, data in writes)


async def test_measurement_limit_caps_stored_weighings_and_events(hass, caplog):
    entry = await setup(hass, password=0x11223344)
    events = async_capture_events(hass, EVENT_MEASUREMENT)

    unique_frames = [
        make_measurement_frame(60.0 + (i % 20) * 0.1, i + 1)
        for i in range(MAX_MEASUREMENTS + 25)
    ]
    # Duplicate every frame in the first batch to verify deduplication before cap.
    all_frames = unique_frames[:10] + unique_frames

    with caplog.at_level(logging.WARNING, logger="custom_components.terraillon_ble.scale"):
        caplog.clear()
        await run_session(hass, entry, measurements=all_frames)
        await hass.async_block_till_done()

    assert len(events) == MAX_MEASUREMENTS
    assert sum(1 for e in events if e.data["latest"]) == 1
    assert events[-1].data["latest"] is True

    warnings = [
        r
        for r in caplog.records
        if r.name == "custom_components.terraillon_ble.scale"
        and r.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert f"measurement limit ({MAX_MEASUREMENTS})" in warnings[0].message


async def test_measurement_limit_also_bounds_malformed_seen_frames(hass):
    entry = await setup(hass, password=0x11223344)
    events = async_capture_events(hass, EVENT_MEASUREMENT)

    # Distinct 2-byte frames fail parse_measurement() but still count toward `seen`.
    malformed = [struct.pack("<H", i) for i in range(MAX_MEASUREMENTS)]
    valid_after_cap = make_measurement_frame(70.0, 1000)

    await run_session(hass, entry, measurements=[*malformed, valid_after_cap])
    await hass.async_block_till_done()

    assert events == []


async def test_exponential_backoff_on_failures_and_reset_on_success(hass):
    entry = await setup(hass, password=0x11223344)
    scale = entry.runtime_data
    device = MagicMock()
    device.name = "01266000000000"

    now = 1000.0
    outcomes = iter(
        [
            TimeoutError(),
            RuntimeError("ble error"),
            TimeoutError(),
            TimeoutError(),
            TimeoutError(),
            None,  # normal session -> resets cooldown to COOLDOWN
            None,
        ]
    )
    talk_calls = 0

    async def fake_talk(_device):
        nonlocal talk_calls
        talk_calls += 1
        outcome = next(outcomes)
        if outcome is not None:
            raise outcome

    with (
        patch.object(scale, "_async_talk", side_effect=fake_talk),
        patch(
            "custom_components.terraillon_ble.scale.time.monotonic",
            side_effect=lambda: now,
        ),
    ):
        expected_cooldowns = [40, 80, 160, MAX_COOLDOWN, MAX_COOLDOWN, COOLDOWN]
        for idx, expected_cooldown in enumerate(expected_cooldowns, start=1):
            scale._async_maybe_connect(device)
            await hass.async_block_till_done()
            assert talk_calls == idx
            assert scale._cooldown == expected_cooldown

            # Blocked right before cooldown elapses.
            now += expected_cooldown - 1
            scale._async_maybe_connect(device)
            await hass.async_block_till_done()
            assert talk_calls == idx

            # Allowed once cooldown has elapsed.
            now += 1

        # Final call confirms reset cooldown (COOLDOWN) allowed reconnecting.
        scale._async_maybe_connect(device)
        await hass.async_block_till_done()
        assert talk_calls == len(expected_cooldowns) + 1
        assert scale._cooldown == COOLDOWN


async def test_session_timeout_triggers_backoff(hass):
    entry = await setup(hass, password=0x11223344)
    scale = entry.runtime_data
    device = MagicMock()
    never = asyncio.Event()

    async def hang(_device):
        await never.wait()

    with (
        patch("custom_components.terraillon_ble.scale.SESSION_TIMEOUT", 0.01),
        patch.object(scale, "_async_talk", side_effect=hang),
    ):
        await scale._async_session(device)

    assert scale._cooldown == COOLDOWN * 2
    assert scale._busy is False


def _raw_measurement_frame(
    mantissa: int,
    exponent: int,
    *,
    flags: int = 0x00,
    seconds: int | None = None,
) -> bytes:
    frame = bytes([flags]) + mantissa.to_bytes(3, "little") + struct.pack("<b", exponent)
    if seconds is not None:
        frame += struct.pack("<i", seconds)
    return frame


@pytest.mark.parametrize(
    ("mantissa", "exponent", "expected"),
    [
        (7250, -2, 72.5),
        (72, 0, 72.0),
        (7, 1, 70.0),
        (5, 2, 500.0),
        (1, MAX_EXPONENT, 1000.0),
        (16_777_215, MIN_EXPONENT, 16.777),
        (0, 0, 0.0),
    ],
)
def test_base10_float_valid_exponents_always_return_float(mantissa, exponent, expected):
    payload = mantissa.to_bytes(3, "little") + struct.pack("<b", exponent)
    result = _base10_float(payload, 0)
    assert type(result) is float
    assert result == expected


@pytest.mark.parametrize("exponent", [-128, MIN_EXPONENT - 1, MAX_EXPONENT + 1, 127])
def test_base10_float_rejects_out_of_range_exponents(exponent):
    payload = (12345).to_bytes(3, "little") + struct.pack("<b", exponent)
    assert _base10_float(payload, 0) is None


@pytest.mark.parametrize(("payload", "offset"), [(b"", 0), (b"\x01\x02\x03", 0), (b"\x01\x02\x03\x00", -1), (b"\x01\x02\x03\x00", 1)])
def test_base10_float_short_or_invalid_offset_returns_none(payload, offset):
    assert _base10_float(payload, offset) is None


def test_parse_measurement_valid_frames():
    now_seconds = int(datetime.now(timezone.utc).timestamp()) - TIMESTAMP_OFFSET
    frame = make_measurement_frame(72.5, now_seconds)
    m = parse_measurement(frame)
    assert m is not None
    assert type(m.weight) is float
    assert m.weight == 72.5
    assert m.timestamp == datetime.fromtimestamp(
        TIMESTAMP_OFFSET + now_seconds, tz=timezone.utc
    )
    assert m.raw == frame.hex()

    # Exact lower timestamp boundary (2010-01-01 00:00:00 UTC) and positive exponent.
    epoch_frame = _raw_measurement_frame(72, 0, flags=0x01, seconds=0)
    m_epoch = parse_measurement(epoch_frame)
    assert m_epoch is not None
    assert type(m_epoch.weight) is float
    assert m_epoch.weight == 72.0
    assert m_epoch.timestamp == datetime(2010, 1, 1, 0, 0, tzinfo=timezone.utc)

    # Exact upper weight boundary (MAX_WEIGHT_KG) without timestamp flag.
    max_frame = _raw_measurement_frame(int(MAX_WEIGHT_KG * 100), -2, flags=0x00)
    m_max = parse_measurement(max_frame)
    assert m_max is not None
    assert type(m_max.weight) is float
    assert m_max.weight == MAX_WEIGHT_KG
    assert m_max.timestamp is None


@pytest.mark.parametrize("frame", [b"", b"\x01", b"\x01\x02", b"\x01\x02\x03\x04"])
def test_parse_measurement_short_frames_return_none(frame):
    assert parse_measurement(frame) is None


def test_parse_measurement_truncated_timestamp_keeps_valid_weight():
    # Flags claim a timestamp (bit 0) but frame is only 7 bytes (< 9).
    frame = _raw_measurement_frame(6500, -2, flags=0x01) + b"\x00\x00"
    m = parse_measurement(frame)
    assert m is not None
    assert type(m.weight) is float
    assert m.weight == 65.0
    assert m.timestamp is None


@pytest.mark.parametrize(
    ("mantissa", "exponent"),
    [
        (0, -2),  # 0.0 kg (== MIN_WEIGHT_KG)
        (0, 0),  # 0.0 kg
        (1, MIN_EXPONENT),  # rounds to 0.0 kg
        (int(MAX_WEIGHT_KG * 100) + 1, -2),  # 500.01 kg (> MAX_WEIGHT_KG)
        (1, MAX_EXPONENT),  # 1000.0 kg (> MAX_WEIGHT_KG)
        (7250, -128),  # extreme negative exponent
        (7250, 127),  # extreme positive exponent
    ],
)
def test_parse_measurement_rejects_invalid_weights_and_exponents(mantissa, exponent):
    assert MIN_WEIGHT_KG == 0.0
    frame = _raw_measurement_frame(mantissa, exponent, flags=0x01, seconds=100)
    assert parse_measurement(frame) is None


@pytest.mark.parametrize(
    "seconds",
    [
        -1,  # 2009-12-31 23:59:59 UTC (before 2010)
        -(2**31),  # 1941
        2**31 - 1,  # 2078
    ],
)
def test_parse_measurement_ignores_aberrant_timestamps(seconds):
    frame = make_measurement_frame(70.0, seconds)
    m = parse_measurement(frame)
    assert m is not None
    assert type(m.weight) is float
    assert m.weight == 70.0
    assert m.timestamp is None


def test_parse_measurement_rejects_timestamp_beyond_future_drift():
    now = datetime.now(timezone.utc)
    just_inside = int((now + MAX_TIMESTAMP_FUTURE_DRIFT - timedelta(minutes=5)).timestamp()) - TIMESTAMP_OFFSET
    just_outside = int((now + MAX_TIMESTAMP_FUTURE_DRIFT + timedelta(minutes=5)).timestamp()) - TIMESTAMP_OFFSET

    m_ok = parse_measurement(make_measurement_frame(70.0, just_inside))
    assert m_ok is not None
    assert m_ok.timestamp is not None

    m_future = parse_measurement(make_measurement_frame(70.0, just_outside))
    assert m_future is not None
    assert m_future.timestamp is None


@pytest.mark.parametrize("exc_type", [OverflowError, OSError, ValueError])
def test_parse_measurement_handles_fromtimestamp_errors(exc_type):
    frame = make_measurement_frame(72.5, 1000)

    class FailingDatetime(datetime):
        @classmethod
        def fromtimestamp(cls, *args, **kwargs):
            raise exc_type("simulated 32-bit timestamp overflow")

    with patch("custom_components.terraillon_ble.scale.datetime", FailingDatetime):
        m = parse_measurement(frame)

    assert m is not None
    assert type(m.weight) is float
    assert m.weight == 72.5
    assert m.timestamp is None


async def test_forged_future_timestamp_cannot_force_latest(hass):
    entry = await setup(hass, password=0x11223344)
    events = async_capture_events(hass, EVENT_MEASUREMENT)

    real_seconds = int(datetime.now(timezone.utc).timestamp()) - TIMESTAMP_OFFSET - 60
    real_frame = make_measurement_frame(68.4, real_seconds)
    forged_2078_frame = make_measurement_frame(199.9, 2**31 - 1)
    extreme_exp_frame = _raw_measurement_frame(999, 127, flags=0x01, seconds=real_seconds)

    await run_session(
        hass,
        entry,
        measurements=[real_frame, forged_2078_frame, extreme_exp_frame],
    )
    await hass.async_block_till_done()

    # Extreme exponent frame is dropped; forged 2078 loses its timestamp and cannot win latest.
    assert len(events) == 2
    assert [(e.data["weight"], e.data["timestamp"] is not None, e.data["latest"]) for e in events] == [
        (199.9, False, False),
        (68.4, True, True),
    ]
    assert hass.states.get("sensor.bathroom_scale_weight").state == "68.4"
    expected_ts = datetime.fromtimestamp(
        TIMESTAMP_OFFSET + real_seconds, tz=timezone.utc
    ).isoformat()
    assert hass.states.get("sensor.bathroom_scale_last_weighing").state == expected_ts


def test_parse_measurement_never_raises_on_arbitrary_bytes():
    rng = random.Random(0)
    samples = [
        bytes([b]) * length
        for b in (0x00, 0x01, 0x7F, 0x80, 0xFF)
        for length in range(0, 16)
    ]
    samples.extend(rng.randbytes(length) for length in range(0, 33) for _ in range(10))

    for data in samples:
        m = parse_measurement(data)
        if m is not None:
            assert type(m.weight) is float
            assert MIN_WEIGHT_KG < m.weight <= MAX_WEIGHT_KG
            if m.timestamp is not None:
                assert m.timestamp >= datetime(2010, 1, 1, tzinfo=timezone.utc)
                assert m.timestamp <= datetime.now(timezone.utc) + MAX_TIMESTAMP_FUTURE_DRIFT


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("AA:BB:CC:DD:EE:FF", 0xAABBCCDD),
        ("aa:bb:cc:dd:ee:ff", 0xAABBCCDD),
        ("01:23:45:67:89:aB", 0x01234567),
        ("00:00:00:00:00:00", 0),
        ("FF:FF:FF:FF:FF:FF", 0xFFFFFFFF),
        ("AA:BB:CC:DD", 0xAABBCCDD),
    ],
)
def test_password_from_address_valid_mac(address, expected):
    assert password_from_address(address) == expected


@pytest.mark.parametrize(
    "address",
    [
        "12345678-1234-5678-9abc-def012345678",
        "",
        "AA:BB:CC",
        "AA",
        "::::",
        "AA:BB:CC:GG:EE:FF",
        "GG:BB:CC:DD:EE:FF",
        "AA:BB:CC:1FF:EE:FF",
        "AA:BB:CC:-1:EE:FF",
        "AA:BB:CC:+1:EE:FF",
        "AA:BB:CC: 1:EE:FF",
        "AA:BB:CC:1:EE:FF",
        "AA-BB-CC-DD-EE-FF",
    ],
)
def test_password_from_address_invalid_or_non_mac_returns_none(address):
    assert password_from_address(address) is None


async def test_scale_password_uuid_address_falls_back_to_zero_and_masks_logs(
    hass, caplog
):
    uuid_addr = "12345678-1234-5678-9abc-def012349e7f"
    masked_uuid = "12345678-1234-5678-9abc-def01234****"
    entry = await setup(hass, address=uuid_addr)

    with caplog.at_level(logging.WARNING, logger="custom_components.terraillon_ble"):
        caplog.clear()
        assert entry.runtime_data.password == 0
        # Repeated access does not spam duplicate warnings.
        assert entry.runtime_data.password == 0

    warnings = [
        r
        for r in caplog.records
        if r.name == "custom_components.terraillon_ble.scale"
        and r.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert masked_uuid in warnings[0].message
    assert "0xA0" in warnings[0].message

    log_text = _component_logs(caplog)
    assert uuid_addr not in log_text
    assert "9e7f" not in log_text.lower()

    # Challenge handling during a session also succeeds without raising.
    challenge = 0x11223344
    with caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble"):
        caplog.clear()
        writes = await run_session(
            hass,
            entry,
            [
                struct.pack("<BI", UPLOAD_CHALLENGE, challenge),
                bytes([UPLOAD_PROFILE_ECHO, 0x01]),
            ],
        )

    assert writes[0] == (CHAR_DOWNLOAD, struct.pack("<BI", CMD_RESULT, challenge ^ 0))
    session_logs = _component_logs(caplog)
    assert uuid_addr not in session_logs
    assert "9e7f" not in session_logs.lower()
    assert masked_uuid in session_logs


async def test_scale_password_uuid_address_uses_stored_password_without_warning(
    hass, caplog
):
    uuid_addr = "12345678-1234-5678-9abc-def012349e7f"
    stored = 0xCAFEBABE
    entry = await setup(hass, password=stored, address=uuid_addr)

    with caplog.at_level(logging.WARNING, logger="custom_components.terraillon_ble"):
        caplog.clear()
        assert entry.runtime_data.password == stored

    assert caplog.records == []


async def test_scale_password_zero_mac_does_not_warn(hass, caplog):
    entry = await setup(hass, address="00:00:00:00:EE:FF")

    with caplog.at_level(logging.WARNING, logger="custom_components.terraillon_ble"):
        caplog.clear()
        assert entry.runtime_data.password == 0

    assert caplog.records == []


async def test_disconnect_error_in_finally_does_not_block_cleanup_or_publish(
    hass, caplog
):
    entry = await setup(hass, password=0x11223344)
    events = async_capture_events(hass, EVENT_MEASUREMENT)
    frame = make_measurement_frame(73.1, 1000)
    callbacks = {}
    disconnect_called = False

    class FailingDisconnectClient:
        services = []
        is_connected = True

        async def start_notify(self, char, cb):
            callbacks[char] = cb

        async def write_gatt_char(self, _char, _data, response=True):
            return None

        async def disconnect(self):
            nonlocal disconnect_called
            disconnect_called = True
            raise BleakError("disconnect boom")

    async def fake_establish_connection(_cls, _device, _name, disconnected_callback):
        client = FailingDisconnectClient()

        async def run_protocol():
            while CHAR_UPLOAD not in callbacks:
                await hass.async_block_till_done()
            callbacks[CHAR_MEASUREMENT](None, bytearray(frame))
            disconnected_callback(client)

        hass.async_create_task(run_protocol())
        return client

    device = MagicMock()
    device.name = "01266000000000"

    with (
        caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble.scale"),
        patch(
            "custom_components.terraillon_ble.scale.establish_connection",
            side_effect=fake_establish_connection,
        ),
    ):
        await entry.runtime_data._async_session(device)
        await hass.async_block_till_done()

    assert disconnect_called is True
    assert entry.runtime_data._busy is False
    assert entry.runtime_data._cooldown == COOLDOWN
    assert len(events) == 1
    assert events[0].data["weight"] == 73.1

    log_text = _component_logs(caplog)
    assert f"{MASKED_ADDRESS}: disconnect failed:" in log_text
    assert ADDRESS not in log_text
    assert "EE:FF" not in log_text


async def test_disconnect_timeout_in_finally_does_not_hang_or_drop_measurements(
    hass, caplog
):
    entry = await setup(hass, password=0x11223344)
    events = async_capture_events(hass, EVENT_MEASUREMENT)
    frame = make_measurement_frame(74.2, 2000)
    callbacks = {}
    never = asyncio.Event()

    class HangingDisconnectClient:
        services = []
        is_connected = True

        async def start_notify(self, char, cb):
            callbacks[char] = cb

        async def write_gatt_char(self, _char, _data, response=True):
            return None

        async def disconnect(self):
            await never.wait()

    async def fake_establish_connection(_cls, _device, _name, disconnected_callback):
        client = HangingDisconnectClient()

        async def run_protocol():
            while CHAR_UPLOAD not in callbacks:
                await hass.async_block_till_done()
            callbacks[CHAR_MEASUREMENT](None, bytearray(frame))
            disconnected_callback(client)

        hass.async_create_task(run_protocol())
        return client

    device = MagicMock()
    device.name = "01266000000000"

    with (
        caplog.at_level(logging.DEBUG, logger="custom_components.terraillon_ble.scale"),
        patch("custom_components.terraillon_ble.scale.DISCONNECT_TIMEOUT", 0.05),
        patch(
            "custom_components.terraillon_ble.scale.establish_connection",
            side_effect=fake_establish_connection,
        ),
    ):
        await entry.runtime_data._async_session(device)
        await hass.async_block_till_done()

    assert entry.runtime_data._busy is False
    assert entry.runtime_data._cooldown == COOLDOWN
    assert len(events) == 1
    assert events[0].data["weight"] == 74.2

    log_text = _component_logs(caplog)
    assert f"{MASKED_ADDRESS}: disconnect failed: TimeoutError()" in log_text
    assert ADDRESS not in log_text


async def test_session_timeout_still_publishes_received_measurements(hass):
    entry = await setup(hass, password=0x11223344)
    events = async_capture_events(hass, EVENT_MEASUREMENT)
    frame = make_measurement_frame(75.3, 3000)
    callbacks = {}
    disconnected = False

    class SilentClient:
        services = []
        is_connected = True

        async def start_notify(self, char, cb):
            callbacks[char] = cb

        async def write_gatt_char(self, _char, _data, response=True):
            return None

        async def disconnect(self):
            nonlocal disconnected
            disconnected = True
            self.is_connected = False

    async def fake_establish_connection(_cls, _device, _name, disconnected_callback):
        client = SilentClient()

        async def send_without_disconnecting():
            while CHAR_UPLOAD not in callbacks:
                await hass.async_block_till_done()
            callbacks[CHAR_MEASUREMENT](None, bytearray(frame))

        hass.async_create_task(send_without_disconnecting())
        return client

    device = MagicMock()
    device.name = "01266000000000"

    with (
        patch("custom_components.terraillon_ble.scale.SESSION_TIMEOUT", 0.05),
        patch(
            "custom_components.terraillon_ble.scale.establish_connection",
            side_effect=fake_establish_connection,
        ),
    ):
        await entry.runtime_data._async_session(device)
        await hass.async_block_till_done()

    assert disconnected is True
    assert entry.runtime_data._busy is False
    assert entry.runtime_data._cooldown == COOLDOWN * 2
    assert len(events) == 1
    assert events[0].data["weight"] == 75.3


async def test_unload_during_active_session_does_not_publish_events(hass):
    entry = await setup(hass, password=0x11223344)
    scale = entry.runtime_data
    events = async_capture_events(hass, EVENT_MEASUREMENT)
    frame = make_measurement_frame(76.4, 4000)
    callbacks = {}
    ready = asyncio.Event()
    disconnect_called = False

    class ActiveClient:
        services = []
        is_connected = True

        async def start_notify(self, char, cb):
            callbacks[char] = cb
            if char == CHAR_UPLOAD:
                callbacks[CHAR_MEASUREMENT](None, bytearray(frame))
                ready.set()

        async def write_gatt_char(self, _char, _data, response=True):
            return None

        async def disconnect(self):
            nonlocal disconnect_called
            disconnect_called = True
            self.is_connected = False

    async def fake_establish_connection(_cls, _device, _name, disconnected_callback):
        return ActiveClient()

    device = MagicMock()
    device.name = "01266000000000"

    with patch(
        "custom_components.terraillon_ble.scale.establish_connection",
        side_effect=fake_establish_connection,
    ):
        scale._async_maybe_connect(device)
        await asyncio.wait_for(ready.wait(), timeout=2)

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

    assert scale._stopped is True
    assert disconnect_called is True
    assert events == []


async def test_cancelled_talk_task_does_not_publish_events(hass):
    entry = await setup(hass, password=0x11223344)
    events = async_capture_events(hass, EVENT_MEASUREMENT)
    frame = make_measurement_frame(77.5, 5000)
    callbacks = {}
    ready = asyncio.Event()

    class ActiveClient:
        services = []
        is_connected = True

        async def start_notify(self, char, cb):
            callbacks[char] = cb
            if char == CHAR_UPLOAD:
                callbacks[CHAR_MEASUREMENT](None, bytearray(frame))
                ready.set()

        async def write_gatt_char(self, _char, _data, response=True):
            return None

        async def disconnect(self):
            self.is_connected = False

    async def fake_establish_connection(_cls, _device, _name, disconnected_callback):
        return ActiveClient()

    device = MagicMock()
    device.name = "01266000000000"

    with patch(
        "custom_components.terraillon_ble.scale.establish_connection",
        side_effect=fake_establish_connection,
    ):
        task = hass.async_create_task(entry.runtime_data._async_talk(device))
        await asyncio.wait_for(ready.wait(), timeout=2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await hass.async_block_till_done()

    assert events == []


@pytest.mark.parametrize(
    ("frame", "password_stored", "expected_opcode"),
    [
        (struct.pack("<BI", UPLOAD_PASSWORD, 0x11223344), None, "a0"),
        (struct.pack("<BI", UPLOAD_CHALLENGE, 0x55667788), 0x11223344, "a1"),
        (bytes([UPLOAD_PROFILE_ECHO, 0x01]), 0x11223344, "c0"),
    ],
)
async def test_on_upload_gatt_write_exception_is_handled_and_logged_masked(
    hass, caplog, frame, password_stored, expected_opcode
):
    entry = await setup(hass, password=password_stored)
    callbacks = {}
    detached_tasks: list[asyncio.Task] = []
    loop = asyncio.get_running_loop()
    unhandled: list[dict] = []
    prev_handler = loop.get_exception_handler()

    def record_unhandled(_loop, context):
        unhandled.append(context)

    class FailingWriteClient:
        services = []
        is_connected = True

        async def start_notify(self, char, cb):
            callbacks[char] = cb

        async def write_gatt_char(self, _char, _data, response=True):
            self.is_connected = False
            raise BleakError("GATT write failed")

        async def disconnect(self):
            self.is_connected = False

    async def fake_establish_connection(_cls, _device, _name, disconnected_callback):
        client = FailingWriteClient()

        async def deliver_like_bleak():
            while CHAR_UPLOAD not in callbacks:
                await hass.async_block_till_done()
            # Bleak invokes async notification callbacks as detached tasks.
            task = asyncio.create_task(callbacks[CHAR_UPLOAD](None, bytearray(frame)))
            detached_tasks.append(task)
            await task

        hass.async_create_task(deliver_like_bleak())
        return client

    device = MagicMock()
    device.name = "01266000000000"

    loop.set_exception_handler(record_unhandled)
    try:
        with (
            caplog.at_level(
                logging.DEBUG, logger="custom_components.terraillon_ble.scale"
            ),
            patch(
                "custom_components.terraillon_ble.scale.establish_connection",
                side_effect=fake_establish_connection,
            ),
        ):
            await asyncio.wait_for(
                entry.runtime_data._async_talk(device), timeout=2
            )
            await hass.async_block_till_done()
    finally:
        loop.set_exception_handler(prev_handler)

    assert len(detached_tasks) == 1
    assert detached_tasks[0].done()
    assert detached_tasks[0].exception() is None
    assert unhandled == []

    log_text = _component_logs(caplog)
    assert (
        f"{MASKED_ADDRESS}: GATT write failed handling command {expected_opcode}:"
        in log_text
    )
    assert ADDRESS not in log_text
    assert "EE:FF" not in log_text


@pytest.mark.parametrize("user_input", [None, {}])
async def test_bluetooth_confirm_without_discovery_aborts_cleanly(hass, user_input):
    flow = TerraillonConfigFlow()
    flow.hass = hass

    result = await flow.async_step_bluetooth_confirm(user_input=user_input)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"
