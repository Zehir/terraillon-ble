"""Dashboard card, page opened from the device, their data and settings."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import panel_custom, websocket_api
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import CONF_ID, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import (
    CONF_APPROXIMATE_WEIGHT,
    CONF_COLOR,
    CONF_SHOW_PERSON_WEIGHT,
    CONF_TOLERANCE,
    DOMAIN,
    PANEL_PATH,
    SIGNAL_HISTORY,
)
from .history import WeighingHistory

SCRIPT = Path(__file__).parent / "www" / "terraillon-ble.js"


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


def _state(history: WeighingHistory) -> dict[str, Any]:
    # Weighings are sent in short, all of them being needed for the graphs:
    # time, weight, id, and scale as an index in "scales". Oldest first.
    scales: dict[str, int] = {}
    points: dict[str | None, list[tuple[int, float, str, int]]] = {
        None: [],
        **{person_id: [] for person_id in history.people},
    }
    names = []
    for w in history.weighings:
        if w.scale not in scales:
            scales[w.scale] = len(scales)
            names.append(history.scale_name(w))
        points[w.person_id].append(
            (int(w.timestamp.timestamp()), w.weight, w.id, scales[w.scale])
        )
    return {
        "tolerance": history.tolerance,
        "show_person_weight": history.show_person_weight,
        "scales": names,
        "unassigned": points[None],
        "people": [
            {
                "id": p[CONF_ID],
                "name": p[CONF_NAME],
                "color": p.get(CONF_COLOR),
                "approximate_weight": p.get(CONF_APPROXIMATE_WEIGHT),
                "points": points[p[CONF_ID]],
            }
            for p in history.persons
        ],
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send the people and weighings, now and after each change."""

    @callback
    def send() -> None:
        connection.send_message(websocket_api.event_message(msg["id"], _state(hass.data[DOMAIN])))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_HISTORY, send)
    connection.send_result(msg["id"])
    send()


# Settings: same as the options of the integration, so administrators only.


def _known_person(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> bool:
    if msg.get("person_id") in (None, *hass.data[DOMAIN].people):
        return True
    connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown person")
    return False


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/save_person",
        vol.Optional("person_id"): str,
        vol.Required("name"): vol.All(str, vol.Strip),
        vol.Optional("approximate_weight"): vol.Any(
            None, vol.All(vol.Coerce(float), vol.Range(min=1, max=300))
        ),
        vol.Optional("color"): vol.Match(r"^#[0-9a-fA-F]{6}$"),
    }
)
@websocket_api.require_admin
@callback
def ws_save_person(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add a person, or edit the one given."""
    if not _known_person(hass, connection, msg):
        return
    history: WeighingHistory = hass.data[DOMAIN]
    person_id = msg.get("person_id")
    if error := history.name_error(msg["name"], person_id):
        connection.send_error(msg["id"], error, error)
        return
    history.async_save_person(
        person_id, msg["name"], msg.get("approximate_weight"), msg.get("color")
    )
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/remove_person",
        vol.Required("person_id"): str,
        vol.Required("delete_weighings"): bool,
    }
)
@websocket_api.require_admin
@callback
def ws_remove_person(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    if not _known_person(hass, connection, msg):
        return
    hass.data[DOMAIN].async_remove_person(msg["person_id"], msg["delete_weighings"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/save_settings",
        vol.Required(CONF_TOLERANCE): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=50)),
        vol.Required(CONF_SHOW_PERSON_WEIGHT): bool,
    }
)
@websocket_api.require_admin
@callback
def ws_save_settings(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    hass.data[DOMAIN].async_save_settings(msg[CONF_TOLERANCE], msg[CONF_SHOW_PERSON_WEIGHT])
    connection.send_result(msg["id"])
