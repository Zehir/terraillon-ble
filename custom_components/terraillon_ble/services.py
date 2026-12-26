"""Actions: read, assign and delete weighings."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .history import WeighingHistory

ATTR_PERSON = "person"
ATTR_UNASSIGNED = "unassigned"
ATTR_WEIGHING_ID = "weighing_id"


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    def find(weighing_ids: list[str]) -> list[tuple[WeighingHistory, list[str]]]:
        """The given weighings, by scale."""
        found = []
        missing = set(weighing_ids)
        for history in hass.data[DOMAIN].values():
            if ids := [i for i in weighing_ids if history.get(i) is not None]:
                found.append((history, ids))
                missing -= set(ids)
        if missing:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_weighing",
                translation_placeholders={"weighing_id": ", ".join(sorted(missing))},
            )
        return found

    def unknown_person(name: str) -> ServiceValidationError:
        return ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_person",
            translation_placeholders={"person": name},
        )

    @callback
    def get_weighings(call: ServiceCall) -> ServiceResponse:
        name = call.data.get(ATTR_PERSON)
        histories: list[WeighingHistory] = list(hass.data[DOMAIN].values())
        if name is not None and not any(h.person_id(name) for h in histories):
            raise unknown_person(name)
        weighings: list[dict[str, Any]] = []
        for history in histories:
            person_id = history.person_id(name) if name is not None else None
            for w in history.weighings:
                if name is not None and (person_id is None or w.person_id != person_id):
                    continue
                if call.data[ATTR_UNASSIGNED] and w.person_id is not None:
                    continue
                weighings.append(
                    {
                        "weighing_id": w.id,
                        "timestamp": w.timestamp.isoformat(),
                        "weight": w.weight,
                        "person": history.people.get(w.person_id),
                        "scale": history.entry.title,
                    }
                )
        weighings.sort(key=lambda w: w["timestamp"])
        return {"weighings": weighings}

    @callback
    def assign_weighing(call: ServiceCall) -> None:
        name = call.data.get(ATTR_PERSON)
        targets = []
        for history, ids in find(call.data[ATTR_WEIGHING_ID]):
            person_id = history.person_id(name) if name is not None else None
            if name is not None and person_id is None:
                raise unknown_person(name)
            targets.append((history, ids, person_id))
        for history, ids, person_id in targets:
            history.async_assign(ids, person_id)

    @callback
    def delete_weighing(call: ServiceCall) -> None:
        for history, ids in find(call.data[ATTR_WEIGHING_ID]):
            history.async_delete(ids)

    ids_schema = vol.All(cv.ensure_list, [cv.string])
    hass.services.async_register(
        DOMAIN,
        "get_weighings",
        get_weighings,
        vol.Schema(
            {
                vol.Optional(ATTR_PERSON): cv.string,
                vol.Optional(ATTR_UNASSIGNED, default=False): cv.boolean,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "assign_weighing",
        assign_weighing,
        vol.Schema(
            {
                vol.Required(ATTR_WEIGHING_ID): ids_schema,
                vol.Optional(ATTR_PERSON): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "delete_weighing",
        delete_weighing,
        vol.Schema({vol.Required(ATTR_WEIGHING_ID): ids_schema}),
    )
