"""Dashboard card, page opened from the device, and the data they show."""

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
    CONF_PEOPLE,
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
    websocket_api.async_register_command(hass, ws_subscribe)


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
        "people": [
            {
                "id": p[CONF_ID],
                "name": p[CONF_NAME],
                "approximate_weight": p.get(CONF_APPROXIMATE_WEIGHT),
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
