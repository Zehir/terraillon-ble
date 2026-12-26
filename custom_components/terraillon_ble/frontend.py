"""Dashboard card, page opened from the device, their data and settings."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import uuid4

import voluptuous as vol

from homeassistant.components import panel_custom, websocket_api
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import CONF_ID, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import (
    CONF_APPROXIMATE_WEIGHT,
    CONF_PEOPLE,
    CONF_SHOW_PERSON_WEIGHT,
    CONF_TOLERANCE,
    DEFAULT_TOLERANCE,
    DOMAIN,
    PANEL_PATH,
    SIGNAL_ANY_HISTORY,
)
from .history import WeighingHistory

SCRIPT = Path(__file__).parent / "www" / "terraillon-ble.js"
MAX_ASSIGNED = 500  # assigned weighings sent to the card


async def async_setup_frontend(hass: HomeAssistant) -> None:
    # The hash makes browsers load the new script after an update.
    content = await hass.async_add_executor_job(SCRIPT.read_bytes)
    path = f"/{DOMAIN}/{SCRIPT.name}"
    url = f"{path}?v={sha256(content).hexdigest()[:8]}"
    await hass.http.async_register_static_paths([StaticPathConfig(path, str(SCRIPT), True)])
    add_extra_js_url(hass, url)
    # Without a title it stays out of the sidebar.
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_PATH,
        webcomponent_name="terraillon-ble-panel",
        module_url=url,
    )
    for command in (ws_subscribe, ws_save_person, ws_remove_person, ws_save_settings):
        websocket_api.async_register_command(hass, command)


def _scale(history: WeighingHistory) -> dict[str, Any]:
    weighings = []
    assigned = 0
    for w in reversed(history.weighings):
        if w.person_id is not None:
            assigned += 1
            if assigned > MAX_ASSIGNED:
                continue
        weighings.append(
            {
                "id": w.id,
                "timestamp": w.timestamp.isoformat(),
                "weight": w.weight,
                "person_id": w.person_id,
            }
        )
    return {
        "entry_id": history.entry.entry_id,
        "title": history.entry.title,
        "tolerance": history.entry.options.get(CONF_TOLERANCE, DEFAULT_TOLERANCE),
        "show_person_weight": history.entry.options.get(CONF_SHOW_PERSON_WEIGHT, True),
        "people": [
            {
                "id": p[CONF_ID],
                "name": p[CONF_NAME],
                "approximate_weight": p.get(CONF_APPROXIMATE_WEIGHT),
                "weighings": sum(w.person_id == p[CONF_ID] for w in history.weighings),
            }
            for p in history.entry.options.get(CONF_PEOPLE, [])
        ],
        "weighings": weighings,
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send the people and weighings, now and after each change."""

    @callback
    def send() -> None:
        scales = [_scale(history) for history in hass.data[DOMAIN].values()]
        connection.send_message(websocket_api.event_message(msg["id"], {"scales": scales}))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_ANY_HISTORY, send)
    connection.send_result(msg["id"])
    send()


# Settings: same as the options of the integration, so administrators only.


def _history(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> WeighingHistory | None:
    """The scale of a command; answers with an error when it or the person is unknown."""
    history = hass.data[DOMAIN].get(msg["entry_id"])
    if history is None or msg.get("person_id") not in (None, *history.people):
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown scale or person")
        return None
    return history


def _save(hass: HomeAssistant, history: WeighingHistory, **changes: Any) -> None:
    entry = history.entry
    hass.config_entries.async_update_entry(entry, options={**entry.options, **changes})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/save_person",
        vol.Required("entry_id"): str,
        vol.Optional("person_id"): str,
        vol.Required("name"): vol.All(str, vol.Strip),
        vol.Optional("approximate_weight"): vol.Any(
            None, vol.All(vol.Coerce(float), vol.Range(min=1, max=300))
        ),
    }
)
@websocket_api.require_admin
@callback
def ws_save_person(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add a person, or edit the one given."""
    if (history := _history(hass, connection, msg)) is None:
        return
    person_id = msg.get("person_id")
    if error := history.name_error(msg["name"], person_id):
        connection.send_error(msg["id"], error, error)
        return
    person = {CONF_ID: person_id or uuid4().hex, CONF_NAME: msg["name"]}
    if (weight := msg.get("approximate_weight")) is not None:
        person[CONF_APPROXIMATE_WEIGHT] = weight
    people = history.entry.options.get(CONF_PEOPLE, [])
    if person_id is None:
        people = [*people, person]
    else:
        people = [person if p[CONF_ID] == person_id else p for p in people]
    _save(hass, history, **{CONF_PEOPLE: people})
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/remove_person",
        vol.Required("entry_id"): str,
        vol.Required("person_id"): str,
        vol.Required("delete_weighings"): bool,
    }
)
@websocket_api.require_admin
@callback
def ws_remove_person(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    if (history := _history(hass, connection, msg)) is None:
        return
    history.async_forget_person(msg["person_id"], msg["delete_weighings"])
    people = [p for p in history.entry.options[CONF_PEOPLE] if p[CONF_ID] != msg["person_id"]]
    _save(hass, history, **{CONF_PEOPLE: people})
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/save_settings",
        vol.Required("entry_id"): str,
        vol.Required(CONF_TOLERANCE): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=50)),
        vol.Required(CONF_SHOW_PERSON_WEIGHT): bool,
    }
)
@websocket_api.require_admin
@callback
def ws_save_settings(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    if (history := _history(hass, connection, msg)) is None:
        return
    _save(hass, history, **{key: msg[key] for key in (CONF_TOLERANCE, CONF_SHOW_PERSON_WEIGHT)})
    connection.send_result(msg["id"])
