"""Weighing history: who weighed what.

Every weighing is stored, assigned to a person or not. A new weighing is
assigned on its own only when a single person can match it; otherwise it stays
unassigned until the user picks someone.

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

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ID, CONF_NAME, UnitOfMass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_APPROXIMATE_WEIGHT,
    CONF_PEOPLE,
    CONF_TOLERANCE,
    DEFAULT_TOLERANCE,
    DOMAIN,
    SIGNAL_ANY_HISTORY,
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
    person_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "timestamp": self.timestamp.isoformat(),
            "weight": self.weight,
            "raw": self.raw,
            "person_id": self.person_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Weighing:
        return cls(
            id=data["id"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
            weight=data["weight"],
            raw=data["raw"],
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
    """Weighings of one scale. Outlives the reloads of its config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.weighings: list[Weighing] = []  # oldest first
        self._deleted: list[str] = []
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}", private=True
        )

    async def async_load(self) -> None:
        if (data := await self._store.async_load()) is None:
            return
        self.weighings = [Weighing.from_dict(item) for item in data["weighings"]]
        self._deleted = data["deleted"]

    async def async_remove_store(self) -> None:
        await self._store.async_remove()

    # People

    @property
    def people(self) -> dict[str, str]:
        """Name of each person, by id."""
        return {p[CONF_ID]: p[CONF_NAME] for p in self.entry.options.get(CONF_PEOPLE, [])}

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

    def _reference(self, person: dict[str, Any], when: datetime) -> float | None:
        """Weight to expect: the person's weighing closest in time, else the one entered."""
        own = [w for w in self.weighings if w.person_id == person[CONF_ID]]
        if own:
            return min(own, key=lambda w: abs(w.timestamp - when)).weight
        return person.get(CONF_APPROXIMATE_WEIGHT)

    def _guess(self, weight: float, when: datetime) -> str | None:
        """The only person who can match, None when in doubt."""
        tolerance = self.entry.options.get(CONF_TOLERANCE, DEFAULT_TOLERANCE)
        matches = []
        for person in self.entry.options.get(CONF_PEOPLE, []):
            reference = self._reference(person, when)
            # Someone whose weight is unknown could be anyone.
            if reference is None or abs(weight - reference) <= tolerance:
                matches.append((person[CONF_ID], reference))
        if len(matches) == 1 and matches[0][1] is not None:
            return matches[0][0]
        return None

    # Reading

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
    def async_add(self, weight: float, timestamp: datetime | None, raw: str) -> Weighing | None:
        """Store a weighing; None if the user already deleted it."""
        if timestamp is not None:
            # The frame holds the time to the second: same frame, same weighing.
            if raw in self._deleted:
                return None
            if (known := next((w for w in self.weighings if w.raw == raw), None)) is not None:
                return known
        when = timestamp or dt_util.utcnow()
        weighing = Weighing(uuid4().hex, when, weight, raw, self._guess(weight, when))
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
        self._deleted = (self._deleted + [w.raw for w in deleted])[-MAX_DELETED:]
        for pid in {w.person_id for w in deleted} - {None}:
            self._rebuild_statistics(pid)
        self._changed()

    @callback
    def async_forget_person(self, person_id: str, delete_weighings: bool) -> None:
        ids = [w.id for w in self.weighings if w.person_id == person_id]
        if delete_weighings:
            self.async_delete(ids)
        else:
            self.async_assign(ids, None)
        clear_statistics(self.hass, [person_id])

    def _changed(self) -> None:
        self._store.async_delay_save(self._data, SAVE_DELAY)
        async_dispatcher_send(self.hass, SIGNAL_HISTORY.format(self.entry.entry_id))
        async_dispatcher_send(self.hass, SIGNAL_ANY_HISTORY)

    def _data(self) -> dict[str, Any]:
        return {
            "weighings": [w.as_dict() for w in self.weighings],
            "deleted": self._deleted,
        }

    # Long-term statistics

    @callback
    def async_update_statistics_names(self) -> None:
        """Follow the names of the people."""
        for person_id in self.people:
            if self.latest_of(person_id) is not None:
                self._write_statistics(person_id, set())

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
            "name": f"{self.entry.title} {name}",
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
