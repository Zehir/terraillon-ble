from datetime import datetime, timezone

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
)

from custom_components.terraillon_ble.const import DOMAIN, EVENT_MEASUREMENT
from custom_components.terraillon_ble.scale import Measurement

ADDRESS = "AA:BB:CC:DD:EE:FF"


async def setup(hass):
    entry = MockConfigEntry(
        domain=DOMAIN, title="Bathroom scale", unique_id=ADDRESS, data={"address": ADDRESS}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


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
