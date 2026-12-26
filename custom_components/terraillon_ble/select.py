"""Select: who the latest weighing belongs to."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import TerraillonConfigEntry
from .const import SIGNAL_HISTORY
from .history import WeighingHistory
from .sensor import PEOPLE_DEVICE


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerraillonConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    history = entry.runtime_data.history
    if history.people and history.owner_id == entry.entry_id:
        async_add_entities([LastPersonSelect(history)])


class LastPersonSelect(SelectEntity):
    """Unknown when the latest weighing is not assigned."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "last_person"
    _attr_unique_id = "last_person"
    _attr_device_info = PEOPLE_DEVICE

    def __init__(self, history: WeighingHistory) -> None:
        self._history = history
        self._attr_options = list(history.people.values())
        self.entity_id = "select.weighings_last_weighing_by"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_HISTORY, self.async_write_ha_state)
        )

    @property
    def available(self) -> bool:
        return self._history.latest is not None

    @property
    def current_option(self) -> str | None:
        latest = self._history.latest
        return self._history.people.get(latest.person_id) if latest else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if (latest := self._history.latest) is None:
            return None
        return {
            "weighing_id": latest.id,
            "weight": latest.weight,
            "weighed_at": latest.timestamp.isoformat(),
        }

    async def async_select_option(self, option: str) -> None:
        if (latest := self._history.latest) is not None:
            self._history.async_assign([latest.id], self._history.person_id(option))
