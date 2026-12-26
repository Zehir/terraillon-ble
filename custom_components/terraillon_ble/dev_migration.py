"""Temporary: import the data of the unreleased per-scale history. Remove before release."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .history import Weighing, WeighingHistory


async def async_import(hass: HomeAssistant, entry: ConfigEntry, history: WeighingHistory) -> None:
    old = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}", private=True)
    if (data := await old.async_load()) is None:
        return
    address = entry.data["address"]
    known = {w.id for w in history.weighings}
    history.weighings += [
        Weighing.from_dict({**w, "scale": address}) for w in data["weighings"] if w["id"] not in known
    ]
    history.weighings.sort(key=lambda w: w.timestamp)
    history._deleted += [f"{address} {raw}" for raw in data["deleted"]]
    history.persons += [p for p in entry.options.get("people", []) if p["id"] not in history.people]
    history.tolerance = entry.options.get("tolerance", history.tolerance)
    history.show_person_weight = entry.options.get("show_person_weight", history.show_person_weight)
    await history._store.async_save(history._data())
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        uid = entity.unique_id.removeprefix(f"{address}_")
        if uid.startswith("person_") or uid in ("unassigned", "last_person"):
            registry.async_update_entity(entity.entity_id, new_unique_id=uid)
    for person_id in history.people:
        if history.latest_of(person_id) is not None:
            history._write_statistics(person_id, set())
    hass.config_entries.async_update_entry(entry, options={})
    await old.async_remove()
