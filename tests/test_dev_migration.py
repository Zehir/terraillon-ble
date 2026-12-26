from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.terraillon_ble.const import DOMAIN

from .test_history import ADDRESS, ALICE, BOB, T0, owners, weigh


async def test_import(hass, hass_storage):
    entry = MockConfigEntry(
        domain=DOMAIN, title="Scale", unique_id=ADDRESS, data={"address": ADDRESS, "password": 5},
        options={"people": [ALICE, BOB], "tolerance": 2, "show_person_weight": False},
    )
    entry.add_to_hass(hass)
    key = f"{DOMAIN}.{entry.entry_id}"
    w = {"id": "x", "timestamp": T0.isoformat(), "weight": 61, "raw": "raw-0-61", "person_id": "a1"}
    hass_storage[key] = {
        "version": 1, "key": key, "data": {"weighings": [w], "deleted": ["raw-0-62"]},
    }
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor", DOMAIN, f"{ADDRESS}_person_a1_weight", config_entry=entry,
        suggested_object_id="pese_personne_poids_alice",
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    history = hass.data[DOMAIN]
    assert owners(history) == [(61, "Alice")]
    assert hass.states.get(old.entity_id).state == "61"
    assert (history.tolerance, history.show_person_weight) == (2, False)
    assert not entry.options
    assert entry.data["password"] == 5
    assert key not in hass_storage
    assert len(hass_storage[DOMAIN]["data"]["people"]) == 2
    weigh(entry, 61)
    weigh(entry, 62)
    assert owners(history) == [(61, "Alice")]
