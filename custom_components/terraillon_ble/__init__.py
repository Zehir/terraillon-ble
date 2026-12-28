"""Terraillon bathroom scales over Bluetooth (Transtek protocol)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN, no_weighings_issue_id, pairing_issue_id
from .scale import TerraillonScale

PLATFORMS = [Platform.SENSOR]

type TerraillonConfigEntry = ConfigEntry[TerraillonScale]


async def async_setup_entry(hass: HomeAssistant, entry: TerraillonConfigEntry) -> bool:
    scale = TerraillonScale(hass, entry)
    entry.runtime_data = scale
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(scale.async_start())
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TerraillonConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: TerraillonConfigEntry) -> None:
    ir.async_delete_issue(hass, DOMAIN, pairing_issue_id(entry.entry_id))
    ir.async_delete_issue(hass, DOMAIN, no_weighings_issue_id(entry.entry_id))
