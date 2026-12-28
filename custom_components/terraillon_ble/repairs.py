"""Repairs flow for confirming unexpected scale pairing requests."""

from __future__ import annotations

from typing import Any

from homeassistant.components.repairs import (
    ConfirmRepairFlow,
    RepairsFlow,
    RepairsFlowResult,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN, ISSUE_PAIRING_REQUEST
from .scale import TerraillonScale


class PairingRequestRepairFlow(RepairsFlow):
    """Let the user accept or reject a pending pairing password."""

    def __init__(self, entry_id: str) -> None:
        self._entry_id = entry_id
        super().__init__()

    def _get_scale(self) -> TerraillonScale | None:
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            return None
        return entry.runtime_data

    def _placeholders(self) -> dict[str, str] | None:
        issue = ir.async_get(self.hass).async_get_issue(self.handler, self.issue_id)
        if issue is not None and issue.translation_placeholders:
            return dict(issue.translation_placeholders)
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is not None and entry.state is ConfigEntryState.LOADED:
            return {"name": entry.title, "address": entry.runtime_data.address}
        return None

    def _abort_stale(self) -> RepairsFlowResult:
        ir.async_delete_issue(self.hass, DOMAIN, self.issue_id)
        return self.async_abort(reason="no_pending_pairing")

    async def async_step_init(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        scale = self._get_scale()
        if scale is None or not scale.has_pending_password:
            return self._abort_stale()
        return self.async_show_menu(
            step_id="init",
            menu_options=["accept", "reject"],
            description_placeholders=self._placeholders(),
        )

    async def async_step_accept(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        scale = self._get_scale()
        if scale is None or not scale.async_accept_pending_password():
            return self._abort_stale()
        return self.async_create_entry(data={})

    async def async_step_reject(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        scale = self._get_scale()
        if scale is None or not scale.async_reject_pending_password():
            return self._abort_stale()
        return self.async_create_entry(data={})


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create a fix flow for a terraillon_ble repair issue."""
    prefix = f"{ISSUE_PAIRING_REQUEST}_"
    if issue_id.startswith(prefix):
        entry_id = (
            data["entry_id"]
            if isinstance(data, dict) and isinstance(data.get("entry_id"), str)
            else issue_id.removeprefix(prefix)
        )
        return PairingRequestRepairFlow(entry_id)
    return ConfirmRepairFlow()
