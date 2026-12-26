"""Terraillon bathroom scales over Bluetooth (Transtek protocol)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, SIGNAL_HISTORY
from .dev_migration import async_import
from .frontend import async_setup_frontend
from .history import WeighingHistory
from .scale import TerraillonScale
from .services import async_setup_services

PLATFORMS = [Platform.SELECT, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type TerraillonConfigEntry = ConfigEntry[TerraillonScale]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    history = WeighingHistory(hass)
    await history.async_load()
    hass.data[DOMAIN] = history
    async_setup_services(hass)
    await async_setup_frontend(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: TerraillonConfigEntry) -> bool:
    history: WeighingHistory = hass.data[DOMAIN]
    await async_import(hass, entry, history)
    enabled = _enabled_entries(hass)
    if history.owner_id not in enabled:
        history.owner_id = enabled[0]
    if history.owner_id == entry.entry_id:
        _remove_stale_entities(hass, history)

    scale = TerraillonScale(hass, entry, history)
    entry.runtime_data = scale
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(scale.async_start())
    async_dispatcher_send(hass, SIGNAL_HISTORY)  # the names of the scales may have changed
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TerraillonConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded and entry.disabled_by is not None:
        _hand_over(hass, entry)
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: TerraillonConfigEntry) -> None:
    if (history := hass.data.get(DOMAIN)) is None:  # never loaded, all entries were disabled
        history = WeighingHistory(hass)
        await history.async_load()
    others = hass.config_entries.async_entries(DOMAIN, include_ignore=False)
    if all(other.entry_id == entry.entry_id for other in others):
        await history.async_clear()
    elif DOMAIN in hass.data:
        _hand_over(hass, entry)
        async_dispatcher_send(hass, SIGNAL_HISTORY)


def _enabled_entries(hass: HomeAssistant) -> list[str]:
    entries = hass.config_entries.async_entries(
        DOMAIN, include_ignore=False, include_disabled=False
    )
    return [entry.entry_id for entry in entries]


def _hand_over(hass: HomeAssistant, entry: TerraillonConfigEntry) -> None:
    """Move the entities common to all the scales to another config entry."""
    history: WeighingHistory = hass.data[DOMAIN]
    if history.owner_id != entry.entry_id:
        return
    others = [entry_id for entry_id in _enabled_entries(hass) if entry_id != entry.entry_id]
    history.owner_id = others[0] if others else None
    if others:
        hass.config_entries.async_schedule_reload(others[0])


def _remove_stale_entities(hass: HomeAssistant, history: WeighingHistory) -> None:
    """Remove the entities of the people who were removed."""
    keep = {f"person_{person_id}_weight" for person_id in history.people}
    if history.people:
        keep |= {"unassigned", "last_person"}
    registry = er.async_get(hass)
    for entry in hass.config_entries.async_entries(DOMAIN):
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            uid = entity.unique_id
            shared = uid.startswith("person_") or uid in ("unassigned", "last_person")
            if shared and uid not in keep:
                registry.async_remove(entity.entity_id)
    devices = dr.async_get(hass)
    if not history.people and (device := devices.async_get_device({(DOMAIN, "people")})):
        devices.async_remove_device(device.id)
