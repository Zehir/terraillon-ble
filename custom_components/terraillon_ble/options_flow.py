"""Options: people, and corrections to the weighing history."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_ID, CONF_NAME, UnitOfMass
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)
from homeassistant.util import dt as dt_util

from .const import CONF_APPROXIMATE_WEIGHT, CONF_TOLERANCE, DOMAIN
from .history import Weighing, WeighingHistory

CONF_ACTION = "action"
CONF_DELETE_WEIGHINGS = "delete_weighings"
CONF_PERSON = "person"
CONF_SHOW = "show"
CONF_WEIGHINGS = "weighings"

ALL = "all"
DELETE = "delete"
UNASSIGNED = "unassigned"

MAX_LISTED = 200


def _kilograms(minimum: float, maximum: float) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=0.1,
            mode=NumberSelectorMode.BOX,
            unit_of_measurement=UnitOfMass.KILOGRAMS,
        )
    )


class TerraillonOptionsFlow(OptionsFlow):
    def __init__(self) -> None:
        self._person_id: str | None = None
        self._show = ALL

    @property
    def _history(self) -> WeighingHistory:
        return self.hass.data[DOMAIN]

    @property
    def _people(self) -> list[dict[str, Any]]:
        return self._history.persons

    def _done(self) -> ConfigFlowResult:
        """Everything is in the history, shared by the scales: no option to save."""
        return self.async_create_entry(data=dict(self.config_entry.options))

    def _select(self, extra: list[str]) -> SelectSelector:
        """People, then fixed choices whose label comes from the translations."""
        return SelectSelector(
            SelectSelectorConfig(
                options=[
                    *(SelectOptionDict(value=p[CONF_ID], label=p[CONF_NAME]) for p in self._people),
                    *(SelectOptionDict(value=value, label=value) for value in extra),
                ],
                mode=SelectSelectorMode.DROPDOWN,
                translation_key="person",
            )
        )

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if DOMAIN not in self.hass.data:
            return self.async_abort(reason="not_loaded")
        steps = ["add_person"]
        if self._people:
            steps += ["edit_person", "remove_person"]
        if self._history.weighings:
            steps.append("weighings")
        steps.append("settings")
        return self.async_show_menu(
            step_id="init",
            menu_options=steps,
            description_placeholders={"unassigned": str(len(self._history.unassigned))},
        )

    # People

    def _person_form(
        self, step_id: str, values: dict[str, Any], errors: dict[str, str]
    ) -> ConfigFlowResult:
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME): TextSelector(),
                vol.Optional(CONF_APPROXIMATE_WEIGHT): _kilograms(1, 300),
            }
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(schema, values),
            errors=errors,
        )

    def _check_name(self, name: str, own_id: str | None = None) -> dict[str, str]:
        error = self._history.name_error(name, own_id)
        return {CONF_NAME: error} if error else {}

    async def async_step_add_person(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            if not (errors := self._check_name(name)):
                self._history.async_save_person(
                    None, name, user_input.get(CONF_APPROXIMATE_WEIGHT)
                )
                return self._done()
        return self._person_form("add_person", user_input or {}, errors)

    async def async_step_edit_person(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._person_id = user_input[CONF_PERSON]
            return await self.async_step_edit_person_details()
        return self.async_show_form(
            step_id="edit_person",
            data_schema=vol.Schema({vol.Required(CONF_PERSON): self._select([])}),
            last_step=False,
        )

    async def async_step_edit_person_details(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            if not (errors := self._check_name(name, self._person_id)):
                self._history.async_save_person(
                    self._person_id, name, user_input.get(CONF_APPROXIMATE_WEIGHT)
                )
                return self._done()
        current = next(p for p in self._people if p[CONF_ID] == self._person_id)
        return self._person_form("edit_person_details", user_input or current, errors)

    async def async_step_remove_person(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._history.async_remove_person(
                user_input[CONF_PERSON], user_input[CONF_DELETE_WEIGHINGS]
            )
            return self._done()
        return self.async_show_form(
            step_id="remove_person",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PERSON): self._select([]),
                    vol.Required(CONF_DELETE_WEIGHINGS, default=False): BooleanSelector(),
                }
            ),
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._history.async_save_settings(
                user_input[CONF_TOLERANCE], self._history.show_person_weight
            )
            return self._done()
        tolerance = self._history.tolerance
        return self.async_show_form(
            step_id="settings",
            data_schema=vol.Schema(
                {vol.Required(CONF_TOLERANCE, default=tolerance): _kilograms(0.1, 50)}
            ),
        )

    # Weighings

    async def async_step_weighings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._show = user_input[CONF_SHOW]
            if self._listed():
                return await self.async_step_edit_weighings()
            errors[CONF_SHOW] = "no_weighings"
        default = UNASSIGNED if self._history.unassigned else ALL
        return self.async_show_form(
            step_id="weighings",
            data_schema=vol.Schema(
                {vol.Required(CONF_SHOW, default=default): self._select([UNASSIGNED, ALL])}
            ),
            errors=errors,
            last_step=False,
        )

    def _listed(self) -> list[Weighing]:
        """Newest first."""
        wanted = None if self._show == UNASSIGNED else self._show
        return [
            w
            for w in reversed(self._history.weighings)
            if self._show == ALL or w.person_id == wanted
        ][:MAX_LISTED]

    async def async_step_edit_weighings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            ids = user_input[CONF_WEIGHINGS]
            action = user_input[CONF_ACTION]
            if ids:
                if action == DELETE:
                    self._history.async_delete(ids)
                else:
                    self._history.async_assign(ids, None if action == UNASSIGNED else action)
                return await self.async_step_init()
            errors[CONF_WEIGHINGS] = "none_selected"

        people = self._history.people
        options = [
            SelectOptionDict(
                value=w.id,
                label=" · ".join(
                    [
                        dt_util.as_local(w.timestamp).strftime("%Y-%m-%d %H:%M"),
                        f"{w.weight:.1f} kg",
                        people.get(w.person_id, "?"),
                    ]
                ),
            )
            for w in self._listed()
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_WEIGHINGS, default=[]): SelectSelector(
                    SelectSelectorConfig(
                        options=options, multiple=True, mode=SelectSelectorMode.LIST
                    )
                ),
                vol.Required(CONF_ACTION): self._select([UNASSIGNED, DELETE]),
            }
        )
        return self.async_show_form(
            step_id="edit_weighings",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )
