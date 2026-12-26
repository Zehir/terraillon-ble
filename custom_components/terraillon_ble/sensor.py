"""Sensors: last weighing, weight of each person, weighings to assign."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfMass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import (
    CONNECTION_BLUETOOTH,
    DeviceEntryType,
    DeviceInfo,
)
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util, slugify

from . import TerraillonConfigEntry
from .const import DOMAIN, PANEL_PATH, SIGNAL_HISTORY, SIGNAL_MEASUREMENT
from .history import WeighingHistory
from .scale import Measurement

# Common to all the scales.
PEOPLE_DEVICE = DeviceInfo(
    identifiers={(DOMAIN, "people")},
    configuration_url=f"homeassistant://{PANEL_PATH}",
    entry_type=DeviceEntryType.SERVICE,
    translation_key="people",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerraillonConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    address = entry.runtime_data.address
    entities: list[SensorEntity] = [
        WeightSensor(entry, address),
        LastWeighingSensor(entry, address),
    ]
    history = entry.runtime_data.history
    if history.people and history.owner_id == entry.entry_id:
        entities.append(UnassignedSensor(history))
        entities.extend(
            PersonWeightSensor(history, pid, name) for pid, name in history.people.items()
        )
    async_add_entities(entities)


def device_info(entry: TerraillonConfigEntry) -> DeviceInfo:
    address = entry.runtime_data.address
    return DeviceInfo(
        identifiers={(DOMAIN, address)},
        connections={(CONNECTION_BLUETOOTH, address)},
        configuration_url=f"homeassistant://{PANEL_PATH}",
        manufacturer="Terraillon",
        name=entry.title,
    )


class _Base(RestoreSensor):
    _attr_has_entity_name = True
    _key: str

    def __init__(self, entry: TerraillonConfigEntry, address: str) -> None:
        self._address = address
        self._attr_translation_key = self._key
        self._attr_unique_id = f"{address}_{self._key}"
        # Entity IDs are in English whatever the language, here and below.
        self.entity_id = f"sensor.{slugify(entry.title)}_{self._key}"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_sensor_data()) is not None:
            self._attr_native_value = self._restore(last.native_value)
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_MEASUREMENT.format(self._address), self._on_measurement
            )
        )

    def _restore(self, value):
        return value

    def _value(self, m: Measurement):
        raise NotImplementedError

    @callback
    def _on_measurement(self, m: Measurement) -> None:
        self._attr_native_value = self._value(m)
        self.async_write_ha_state()


class WeightSensor(_Base):
    _key = "weight"
    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_suggested_display_precision = 1

    def _value(self, m: Measurement) -> float:
        return m.weight


class LastWeighingSensor(_Base):
    _key = "last_weighing"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def _restore(self, value):
        if isinstance(value, str):
            return dt_util.parse_datetime(value)
        return value

    def _value(self, m: Measurement) -> datetime:
        return m.timestamp or dt_util.utcnow()


class _HistorySensor(SensorEntity):
    """Computed from the stored history, so it follows corrections."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_info = PEOPLE_DEVICE

    def __init__(self, history: WeighingHistory) -> None:
        self._history = history

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_HISTORY, self.async_write_ha_state)
        )


class UnassignedSensor(_HistorySensor):
    _attr_translation_key = "unassigned"
    _attr_unique_id = "unassigned"

    def __init__(self, history: WeighingHistory) -> None:
        super().__init__(history)
        self.entity_id = "sensor.weighings_to_assign"

    @property
    def native_value(self) -> int:
        return len(self._history.unassigned)


class PersonWeightSensor(_HistorySensor):
    # No state class: Home Assistant would compute statistics that keep the
    # weighings assigned by mistake. history.py writes them instead.
    _attr_translation_key = "person_weight"
    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_suggested_display_precision = 1

    def __init__(self, history: WeighingHistory, person_id: str, name: str) -> None:
        super().__init__(history)
        self._person_id = person_id
        self._attr_unique_id = f"person_{person_id}_weight"
        self._attr_translation_placeholders = {"person": name}
        self.entity_id = f"sensor.weighings_weight_{slugify(name)}"

    @property
    def native_value(self) -> float | None:
        latest = self._history.latest_of(self._person_id)
        return latest.weight if latest else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if (latest := self._history.latest_of(self._person_id)) is None:
            return None
        return {"weighing_id": latest.id, "weighed_at": latest.timestamp.isoformat()}
