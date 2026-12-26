"""Terraillon bathroom scales over Bluetooth (Transtek protocol)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, SIGNAL_ANY_HISTORY
from .frontend import async_setup_frontend
from .history import WeighingHistory, clear_statistics
from .scale import TerraillonScale
from .services import async_setup_services

PLATFORMS = [Platform.SELECT, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type TerraillonConfigEntry = ConfigEntry[TerraillonScale]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    # Histories stay here across reloads, so that a weighing received during a
    # reload is not lost.
    hass.data[DOMAIN] = {}
    async_setup_services(hass)
    await async_setup_frontend(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: TerraillonConfigEntry) -> bool:
    if (history := hass.data[DOMAIN].get(entry.entry_id)) is None:
        history = WeighingHistory(hass, entry)
        await history.async_load()
        hass.data[DOMAIN][entry.entry_id] = history
    history.async_update_statistics_names()

    scale = TerraillonScale(hass, entry, history)
    entry.runtime_data = scale
    _remove_stale_entities(hass, entry, history)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(scale.async_start())
    async_dispatcher_send(hass, SIGNAL_ANY_HISTORY)  # people may have changed

    options = entry.options

    async def on_update(hass: HomeAssistant, entry: TerraillonConfigEntry) -> None:
        # Pairing updates the data: only a change of options needs a reload,
        # which would cut the Bluetooth session.
        if entry.options != options:
            await hass.config_entries.async_reload(entry.entry_id)

    entry.async_on_unload(entry.add_update_listener(on_update))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TerraillonConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: TerraillonConfigEntry) -> None:
    history = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None) or WeighingHistory(hass, entry)
    clear_statistics(hass, history.people)
    await history.async_remove_store()
    async_dispatcher_send(hass, SIGNAL_ANY_HISTORY)


def _remove_stale_entities(
    hass: HomeAssistant, entry: TerraillonConfigEntry, history: WeighingHistory
) -> None:
    """Remove the entities of the people who were removed."""
    address = entry.runtime_data.address
    prefix = f"{address}_person_"
    keep = {f"{prefix}{person_id}_weight" for person_id in history.people}
    if history.people:
        keep |= {f"{address}_unassigned", f"{address}_last_person"}
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        uid = entity.unique_id
        ours = uid.startswith(prefix) or uid.endswith(("_unassigned", "_last_person"))
        if ours and uid not in keep:
            registry.async_remove(entity.entity_id)
