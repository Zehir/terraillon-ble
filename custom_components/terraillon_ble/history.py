"""Weighing history: who weighed what.

Every weighing is stored, assigned to a person or not. A new weighing is
assigned on its own only when a single person can match it; otherwise it stays
unassigned until the user picks someone. People, weighings and settings are
shared by all the scales.

The history of each person is also mirrored in the long-term statistics, as an
external statistic: unlike the states of a sensor, those can be corrected when
a weighing is moved or deleted, and dated when the weighing took place.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import uuid4

from homeassistant.const import CONF_ADDRESS, CONF_ID, CONF_NAME, UnitOfMass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    COLORS,
    CONF_APPROXIMATE_WEIGHT,
    CONF_COLOR,
    CONF_PEOPLE,
    CONF_SHOW_PERSON_WEIGHT,
    CONF_TOLERANCE,
    DEFAULT_TOLERANCE,
    DOMAIN,
    SIGNAL_HISTORY,
)

STORAGE_VERSION = 1
SAVE_DELAY = 1  # s
MAX_DELETED = 200  # frames remembered, so that a deleted weighing never comes back


@dataclass
class Weighing:
    id: str
    timestamp: datetime
    weight: float
    raw: str
    scale: str  # Bluetooth address
    person_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "timestamp": self.timestamp.isoformat(),
            "weight": self.weight,
            "raw": self.raw,
            "scale": self.scale,
            "person_id": self.person_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Weighing:
        return cls(
            id=data["id"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
            weight=data["weight"],
            raw=data["raw"],
            scale=data["scale"],
            person_id=data["person_id"],
        )


def statistic_id(person_id: str) -> str:
    return f"{DOMAIN}:weight_{person_id}"


def _hour(timestamp: datetime) -> datetime:
    return dt_util.as_utc(timestamp).replace(minute=0, second=0, microsecond=0)


def clear_statistics(hass: HomeAssistant, person_ids: Iterable[str]) -> None:
    ids = [statistic_id(person_id) for person_id in person_ids]
    if not ids or "recorder" not in hass.config.components:
        return
    from homeassistant.components.recorder import get_instance

    get_instance(hass).async_clear_statistics(ids)


class WeighingHistory:
    """People, their weighings on every scale, and the settings."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        # Config entry holding the entities common to all the scales.
        self.owner_id: str | None = None
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, DOMAIN, private=True)
        self.persons: list[dict[str, Any]] = []
        self.weighings: list[Weighing] = []  # oldest first
        self._deleted: list[str] = []
        self.tolerance = DEFAULT_TOLERANCE
        self.show_person_weight = True

    async def async_load(self) -> None:
        if (data := await self._store.async_load()) is None:
            return
        self.persons = []
        for person in data[CONF_PEOPLE]:
            self.persons.append({CONF_COLOR: self._free_color(), **person})
        self.weighings = [Weighing.from_dict(item) for item in data["weighings"]]
        self._deleted = data["deleted"]
        self.tolerance = data[CONF_TOLERANCE]
        self.show_person_weight = data[CONF_SHOW_PERSON_WEIGHT]

    # People and settings

    @property
    def people(self) -> dict[str, str]:
        """Name of each person, by id."""
        return {p[CONF_ID]: p[CONF_NAME] for p in self.persons}

    def person_id(self, name: str) -> str | None:
        wanted = name.strip().casefold()
        return next((pid for pid, n in self.people.items() if n.casefold() == wanted), None)

    def name_error(self, name: str, own_id: str | None = None) -> str | None:
        """Why this name can't be used: a key of the options' errors."""
        if not name:
            return "name_required"
        if self.person_id(name) not in (None, own_id):
            return "name_exists"
        return None

    @callback
    def async_save_person(
        self,
        person_id: str | None,
        name: str,
        approximate_weight: float | None,
        color: str | None = None,
    ) -> None:
        """Add a person, or edit the one given. Without a color, keep it or choose one."""
        if color is None:
            current = next((p for p in self.persons if p[CONF_ID] == person_id), {})
            color = current.get(CONF_COLOR) or self._free_color()
        person = {CONF_ID: person_id or uuid4().hex, CONF_NAME: name, CONF_COLOR: color}
        if approximate_weight is not None:
            person[CONF_APPROXIMATE_WEIGHT] = approximate_weight
        if person_id is None:
            self.persons.append(person)
        else:
            self.persons = [person if p[CONF_ID] == person_id else p for p in self.persons]
            if self.latest_of(person_id) is not None:
                self._write_statistics(person_id, set())  # follow the name
        self._people_changed()

    def _free_color(self) -> str:
        """The first color used the least."""
        used = [p.get(CONF_COLOR) for p in self.persons]
        return min(COLORS, key=used.count)

    @callback
    def async_remove_person(self, person_id: str, delete_weighings: bool) -> None:
        ids = [w.id for w in self.weighings if w.person_id == person_id]
        self.persons = [p for p in self.persons if p[CONF_ID] != person_id]
        if delete_weighings:
            self.async_delete(ids)
        else:
            self.async_assign(ids, None)
        clear_statistics(self.hass, [person_id])
        self._people_changed()

    @callback
    def async_save_settings(self, tolerance: float, show_person_weight: bool) -> None:
        self.tolerance = tolerance
        self.show_person_weight = show_person_weight
        self._changed()

    def _people_changed(self) -> None:
        self._changed()
        # Each person has entities, created with the config entry.
        if self.owner_id is not None:
            self.hass.config_entries.async_schedule_reload(self.owner_id)

    def _reference(self, person: dict[str, Any], when: datetime) -> float | None:
        """Weight to expect: the person's weighing closest in time, else the one entered."""
        own = [w for w in self.weighings if w.person_id == person[CONF_ID]]
        if own:
            return min(own, key=lambda w: abs(w.timestamp - when)).weight
        return person.get(CONF_APPROXIMATE_WEIGHT)

    def _guess(self, weight: float, when: datetime) -> str | None:
        """The only person who can match, None when in doubt."""
        matches = []
        for person in self.persons:
            reference = self._reference(person, when)
            # Someone whose weight is unknown could be anyone.
            if reference is None or abs(weight - reference) <= self.tolerance:
                matches.append((person[CONF_ID], reference))
        if len(matches) == 1 and matches[0][1] is not None:
            return matches[0][0]
        return None

    # Reading

    def scale_name(self, weighing: Weighing) -> str | None:
        """None once the scale was removed."""
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ADDRESS) == weighing.scale:
                return entry.title
        return None

    @property
    def latest(self) -> Weighing | None:
        return self.weighings[-1] if self.weighings else None

    @property
    def unassigned(self) -> list[Weighing]:
        return [w for w in self.weighings if w.person_id is None]

    def latest_of(self, person_id: str) -> Weighing | None:
        return next((w for w in reversed(self.weighings) if w.person_id == person_id), None)

    def get(self, weighing_id: str) -> Weighing | None:
        return next((w for w in self.weighings if w.id == weighing_id), None)

    # Writing

    @callback
    def async_add(
        self, scale: str, weight: float, timestamp: datetime | None, raw: str
    ) -> Weighing | None:
        """Store a weighing; None if the user already deleted it."""
        if timestamp is not None:
            # The frame holds the time to the second: same frame, same weighing.
            if f"{scale} {raw}" in self._deleted:
                return None
            for known in self.weighings:
                if known.raw == raw and known.scale == scale:
                    return known
        when = timestamp or dt_util.utcnow()
        weighing = Weighing(uuid4().hex, when, weight, raw, scale, self._guess(weight, when))
        self.weighings.append(weighing)
        self.weighings.sort(key=lambda w: w.timestamp)
        if weighing.person_id is not None:
            self._write_statistics(weighing.person_id, {_hour(when)})
        self._changed()
        return weighing

    @callback
    def async_assign(self, weighing_ids: Iterable[str], person_id: str | None) -> None:
        ids = set(weighing_ids)
        moved = [w for w in self.weighings if w.id in ids and w.person_id != person_id]
        if not moved:
            return
        previous = {w.person_id for w in moved} - {None}
        for weighing in moved:
            weighing.person_id = person_id
        for pid in previous:
            self._rebuild_statistics(pid)
        if person_id is not None:
            self._write_statistics(person_id, {_hour(w.timestamp) for w in moved})
        self._changed()

    @callback
    def async_delete(self, weighing_ids: Iterable[str]) -> None:
        ids = set(weighing_ids)
        deleted = [w for w in self.weighings if w.id in ids]
        if not deleted:
            return
        self.weighings = [w for w in self.weighings if w.id not in ids]
        self._deleted = (self._deleted + [f"{w.scale} {w.raw}" for w in deleted])[-MAX_DELETED:]
        for pid in {w.person_id for w in deleted} - {None}:
            self._rebuild_statistics(pid)
        self._changed()

    def _changed(self) -> None:
        self._store.async_delay_save(self._data, SAVE_DELAY)
        async_dispatcher_send(self.hass, SIGNAL_HISTORY)

    def _data(self) -> dict[str, Any]:
        return {
            CONF_PEOPLE: self.persons,
            "weighings": [w.as_dict() for w in self.weighings],
            "deleted": self._deleted,
            CONF_TOLERANCE: self.tolerance,
            CONF_SHOW_PERSON_WEIGHT: self.show_person_weight,
        }

    # Long-term statistics

    def _rebuild_statistics(self, person_id: str) -> None:
        clear_statistics(self.hass, [person_id])
        hours = {_hour(w.timestamp) for w in self.weighings if w.person_id == person_id}
        if hours:
            self._write_statistics(person_id, hours)

    def _write_statistics(self, person_id: str, hours: set[datetime]) -> None:
        """Write the given hours from the history."""
        name = self.people.get(person_id)
        if name is None or "recorder" not in self.hass.config.components:
            return
        from homeassistant.components.recorder import models
        from homeassistant.components.recorder.statistics import async_add_external_statistics

        weights: dict[datetime, list[float]] = {}
        for w in self.weighings:
            if w.person_id == person_id and (hour := _hour(w.timestamp)) in hours:
                weights.setdefault(hour, []).append(w.weight)

        metadata: dict[str, Any] = {
            "has_sum": False,
            "name": f"{name} (Terraillon BLE)",
            "source": DOMAIN,
            "statistic_id": statistic_id(person_id),
            "unit_of_measurement": UnitOfMass.KILOGRAMS,
        }
        # These keys depend on the version of Home Assistant.
        if hasattr(models, "StatisticMeanType"):
            metadata["mean_type"] = models.StatisticMeanType.ARITHMETIC
        else:
            metadata["has_mean"] = True
        if "unit_class" in models.StatisticMetaData.__annotations__:
            metadata["unit_class"] = "mass"

        async_add_external_statistics(
            self.hass,
            metadata,
            [
                {
                    "start": hour,
                    "mean": sum(values) / len(values),
                    "min": min(values),
                    "max": max(values),
                }
                for hour, values in sorted(weights.items())
            ],
        )
