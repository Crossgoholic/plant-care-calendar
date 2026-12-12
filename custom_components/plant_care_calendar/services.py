"""Home Assistant Actions (Services) for querying, completing, and skipping plant care tasks."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import (
    CARE_TYPES,
    DOMAIN,
    SERVICE_COMPLETE_TASK,
    SERVICE_GET_TASKS,
    SERVICE_SKIP_TASK,
)
from .coordinator import PlantCareCoordinator

GET_TASKS_SCHEMA = vol.Schema(
    {
        vol.Optional("plant_id"): cv.string,
        vol.Optional("plant_name"): cv.string,
        vol.Optional("area_id"): cv.string,
        vol.Optional("area_name"): cv.string,
        vol.Optional("care_type"): vol.In(CARE_TYPES),
        vol.Optional("status", default="all"): vol.In(
            ("all", "open", "overdue", "due", "upcoming", "scheduled", "history")
        ),
        vol.Optional("days_ahead"): vol.Coerce(int),
        vol.Optional("include_history", default=False): cv.boolean,
    }
)

COMPLETE_TASK_SCHEMA = vol.Schema(
    {
        vol.Optional("task_id"): cv.string,
        vol.Optional("plant_id"): cv.string,
        vol.Optional("rule_id"): cv.string,
        vol.Optional("performed_at"): cv.string,
        vol.Optional("amount_used", default=""): cv.string,
        vol.Optional("note", default=""): cv.string,
    }
)

SKIP_TASK_SCHEMA = vol.Schema(
    {
        vol.Optional("task_id"): cv.string,
        vol.Optional("plant_id"): cv.string,
        vol.Optional("rule_id"): cv.string,
        vol.Optional("note", default=""): cv.string,
    }
)


def _first_coordinator(hass: HomeAssistant) -> PlantCareCoordinator:
    entries: dict[str, PlantCareCoordinator] = hass.data.get(DOMAIN, {}).get("entries", {})
    if not entries:
        raise HomeAssistantError("Plant Care Calendar integration is not configured")
    return next(iter(entries.values()))


def async_register_services(hass: HomeAssistant) -> None:
    """Register domain services idempotently."""

    async def _handle_get_tasks(call: ServiceCall) -> ServiceResponse:
        coord = _first_coordinator(hass)
        data: dict[str, Any] = coord.query_tasks(
            plant_id=call.data.get("plant_id"),
            plant_name=call.data.get("plant_name"),
            area_id=call.data.get("area_id"),
            area_name=call.data.get("area_name"),
            care_type=call.data.get("care_type"),
            status=call.data.get("status", "all"),
            days_ahead=call.data.get("days_ahead"),
            include_history=bool(call.data.get("include_history", False)),
        )
        return data

    async def _handle_complete_task(call: ServiceCall) -> None:
        coord = _first_coordinator(hass)
        try:
            await coord.async_complete_task(
                task_id=call.data.get("task_id"),
                plant_id=call.data.get("plant_id"),
                rule_id=call.data.get("rule_id"),
                performed_at=call.data.get("performed_at"),
                amount_used=call.data.get("amount_used", ""),
                note=call.data.get("note", ""),
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_skip_task(call: ServiceCall) -> None:
        coord = _first_coordinator(hass)
        try:
            await coord.async_skip_task(
                task_id=call.data.get("task_id"),
                plant_id=call.data.get("plant_id"),
                rule_id=call.data.get("rule_id"),
                note=call.data.get("note", ""),
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

    if not hass.services.has_service(DOMAIN, SERVICE_GET_TASKS):
        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_TASKS,
            _handle_get_tasks,
            schema=GET_TASKS_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_COMPLETE_TASK):
        hass.services.async_register(
            DOMAIN,
            SERVICE_COMPLETE_TASK,
            _handle_complete_task,
            schema=COMPLETE_TASK_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_SKIP_TASK):
        hass.services.async_register(
            DOMAIN,
            SERVICE_SKIP_TASK,
            _handle_skip_task,
            schema=SKIP_TASK_SCHEMA,
        )
