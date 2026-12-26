"""Actions: read, assign and delete weighings."""

from __future__ import annotations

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
    history: WeighingHistory = hass.data[DOMAIN]

    def check(weighing_ids: list[str]) -> None:
        if missing := [i for i in weighing_ids if history.get(i) is None]:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_weighing",
                translation_placeholders={"weighing_id": ", ".join(missing)},
            )

    def person(call: ServiceCall) -> str | None:
        if (name := call.data.get(ATTR_PERSON)) is None:
            return None
        if (person_id := history.person_id(name)) is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_person",
                translation_placeholders={"person": name},
            )
        return person_id

    @callback
    def get_weighings(call: ServiceCall) -> ServiceResponse:
        person_id = person(call)
        return {
            "weighings": [
                {
                    "weighing_id": w.id,
                    "timestamp": w.timestamp.isoformat(),
                    "weight": w.weight,
                    "person": history.people.get(w.person_id),
                    "scale": history.scale_name(w),
                }
                for w in history.weighings
                if (person_id is None or w.person_id == person_id)
                and not (call.data[ATTR_UNASSIGNED] and w.person_id is not None)
            ]
        }

    @callback
    def assign_weighing(call: ServiceCall) -> None:
        check(call.data[ATTR_WEIGHING_ID])
        history.async_assign(call.data[ATTR_WEIGHING_ID], person(call))

    @callback
    def delete_weighing(call: ServiceCall) -> None:
        check(call.data[ATTR_WEIGHING_ID])
        history.async_delete(call.data[ATTR_WEIGHING_ID])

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
