"""Sensors: weight and time of the last weighing."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import UnitOfMass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import TerraillonConfigEntry
from .const import DOMAIN, SIGNAL_MEASUREMENT
from .scale import Measurement


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerraillonConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    address = entry.runtime_data.address
    async_add_entities([WeightSensor(entry, address), LastWeighingSensor(entry, address)])


class _Base(RestoreSensor):
    _attr_has_entity_name = True
    _key: str
    _unique_suffix: str

    def __init__(self, entry: TerraillonConfigEntry, address: str) -> None:
        self._address = address
        self._attr_translation_key = self._key
        self._attr_unique_id = f"{address}_{self._unique_suffix}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, address)},
            connections={(CONNECTION_BLUETOOTH, address)},
            manufacturer="Terraillon",
            name=entry.title,
        )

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
    _unique_suffix = "poids"  # kept from the first release, do not change
    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_suggested_display_precision = 1

    def _value(self, m: Measurement) -> float:
        return m.weight


class LastWeighingSensor(_Base):
    _key = "last_weighing"
    _unique_suffix = "derniere_pesee"  # kept from the first release, do not change
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def _restore(self, value):
        if isinstance(value, str):
            return dt_util.parse_datetime(value)
        return value

    def _value(self, m: Measurement) -> datetime:
        return m.timestamp or dt_util.utcnow()
