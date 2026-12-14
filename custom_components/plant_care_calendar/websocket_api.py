"""WebSocket API commands powering the Plant Care sidebar panel."""

from __future__ import annotations

from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .ai_enrichment import enrich_plant_with_openrouter, merge_enriched_rules
from .const import DOMAIN, OPEN_STATUSES, PLANT_TYPES, STATUS_DUE, STATUS_OVERDUE
from .coordinator import PlantCareCoordinator
from .public_sources import default_rules_for_type, preview_public_plant_draft, search_public_sources
from .scheduler import format_dosage


def _get_coordinator(hass: HomeAssistant, entry_id: str | None = None) -> PlantCareCoordinator | None:
    entries: dict[str, PlantCareCoordinator] = hass.data.get(DOMAIN, {}).get("entries", {})
    if not entries:
        return None
    if entry_id and entry_id in entries:
        return entries[entry_id]
    return next(iter(entries.values()))


def _build_dashboard_payload(coord: PlantCareCoordinator) -> dict[str, Any]:
    tasks_by_plant: dict[str, list[dict[str, Any]]] = {}
    for t in coord.tasks:
        tasks_by_plant.setdefault(t.plant_id, []).append(t.to_dict())

    plants_out = []
    for p in coord.storage.plants:
        p_tasks = tasks_by_plant.get(p.plant_id, [])
        due_count = sum(1 for t in p_tasks if t["status"] in (STATUS_DUE, STATUS_OVERDUE))
        rules_enriched = [
            {
                **r.to_dict(),
                "calculated_amount": format_dosage(p.area_sqm, r.dosage_per_sqm, r.dosage_text),
            }
            for r in p.rules
        ]
        plants_out.append(
            {
                **p.to_dict(),
                "area_name": coord.get_area_name(p.area_id),
                "rules": rules_enriched,
                "next_task": p_tasks[0] if p_tasks else None,
                "due_count": due_count,
            }
        )

    plant_map = {p.plant_id: p for p in coord.storage.plants}
    history_out = []
    for h in reversed(coord.storage.history[-150:]):
        p = plant_map.get(h.plant_id)
        rule_title = h.rule_id
        if p:
            for r in p.rules:
                if r.rule_id == h.rule_id:
                    rule_title = r.title
                    break
        history_out.append(
            {
                **h.to_dict(),
                "plant_name": p.name if p else h.plant_id,
                "area_name": coord.get_area_name(p.area_id) if p else "",
                "rule_title": rule_title,
            }
        )

    opb_id, opb_secret = coord.openplantbook_credentials
    return {
        "entry_id": coord.entry.entry_id,
        "language": coord.language,
        "default_lead_days": coord.default_lead_days,
        "calendar_horizon_years": coord.calendar_horizon_years,
        "per_plant_devices": coord.per_plant_devices,
        "public_sources": {
            "wikipedia": True,
            "openplantdb": True,
            "perenual": bool(coord.perenual_api_key),
            "openplantbook": bool(opb_id and opb_secret),
            "openrouter": bool(coord.openrouter_api_key),
        },
        "openrouter_model": coord.openrouter_model,
        "climate_region": coord.climate_region,
        "starter_rules_by_type": {
            pt: default_rules_for_type(pt, language=coord.language)
            for pt in PLANT_TYPES
        },
        "temp_c": coord.temp_c,
        "weather_state": coord.weather_state,
        "weather_banner": coord.weather_banner,
        "counts": {
            "overdue": sum(1 for t in coord.open_tasks if t.status == STATUS_OVERDUE),
            "due": sum(1 for t in coord.open_tasks if t.status == STATUS_DUE),
            "upcoming": sum(1 for t in coord.open_tasks if t.status not in (STATUS_DUE, STATUS_OVERDUE)),
            "open": len(coord.open_tasks),
            "plants": len(coord.storage.plants),
        },
        "areas": [a.to_dict() for a in coord.storage.areas],
        "plants": plants_out,
        "tasks": [t.to_dict() for t in coord.tasks],
        "open_tasks": [t.to_dict() for t in coord.open_tasks if t.status in OPEN_STATUSES],
        "history": history_out,
        "templates": [t.to_dict() for t in coord.get_all_templates()],
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get_dashboard"})
@callback
def ws_get_dashboard(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    connection.send_result(msg["id"], _build_dashboard_payload(coord))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/get_plant_detail",
        vol.Required("plant_id"): str,
        vol.Optional("year"): int,
    }
)
@callback
def ws_get_plant_detail(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    try:
        detail = coord.get_plant_detail(msg["plant_id"], year=msg.get("year"))
    except ValueError as err:
        connection.send_error(msg["id"], "not_found", str(err))
        return
    connection.send_result(msg["id"], detail)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/complete_task",
        vol.Optional("task_id"): str,
        vol.Optional("plant_id"): str,
        vol.Optional("rule_id"): str,
        vol.Optional("performed_at"): str,
        vol.Optional("amount_used", default=""): str,
        vol.Optional("note", default=""): str,
    }
)
@websocket_api.async_response
async def ws_complete_task(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    try:
        entry = await coord.async_complete_task(
            task_id=msg.get("task_id"),
            plant_id=msg.get("plant_id"),
            rule_id=msg.get("rule_id"),
            performed_at=msg.get("performed_at"),
            amount_used=msg.get("amount_used", ""),
            note=msg.get("note", ""),
        )
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_input", str(err))
        return
    connection.send_result(msg["id"], {"entry": entry.to_dict(), "dashboard": _build_dashboard_payload(coord)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/skip_task",
        vol.Optional("task_id"): str,
        vol.Optional("plant_id"): str,
        vol.Optional("rule_id"): str,
        vol.Optional("note", default=""): str,
    }
)
@websocket_api.async_response
async def ws_skip_task(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    try:
        entry = await coord.async_skip_task(
            task_id=msg.get("task_id"),
            plant_id=msg.get("plant_id"),
            rule_id=msg.get("rule_id"),
            note=msg.get("note", ""),
        )
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_input", str(err))
        return
    connection.send_result(msg["id"], {"entry": entry.to_dict(), "dashboard": _build_dashboard_payload(coord)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/delete_history",
        vol.Required("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_delete_history(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    await coord.async_delete_history_entry(msg["entry_id"])
    connection.send_result(msg["id"], _build_dashboard_payload(coord))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/upsert_area",
        vol.Optional("area_id"): str,
        vol.Required("name"): str,
        vol.Optional("icon", default="mdi:sprout"): str,
    }
)
@websocket_api.async_response
async def ws_upsert_area(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    area = await coord.async_upsert_area(msg)
    connection.send_result(msg["id"], {"area": area.to_dict(), "dashboard": _build_dashboard_payload(coord)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/delete_area",
        vol.Required("area_id"): str,
    }
)
@websocket_api.async_response
async def ws_delete_area(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    try:
        await coord.async_delete_area(msg["area_id"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_input", str(err))
        return
    connection.send_result(msg["id"], _build_dashboard_payload(coord))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/upsert_plant",
        vol.Required("plant"): dict,
    }
)
@websocket_api.async_response
async def ws_upsert_plant(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    try:
        plant = await coord.async_upsert_plant(msg["plant"])
    except (KeyError, ValueError, TypeError) as err:
        connection.send_error(msg["id"], "invalid_input", str(err))
        return
    connection.send_result(msg["id"], {"plant": plant.to_dict(), "dashboard": _build_dashboard_payload(coord)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/delete_plant",
        vol.Required("plant_id"): str,
    }
)
@websocket_api.async_response
async def ws_delete_plant(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    await coord.async_delete_plant(msg["plant_id"])
    connection.send_result(msg["id"], _build_dashboard_payload(coord))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/instantiate_template",
        vol.Required("template_id"): str,
        vol.Optional("name"): str,
        vol.Optional("area_id"): str,
        vol.Optional("area_sqm"): vol.Any(None, float, int),
        vol.Optional("notes", default=""): str,
    }
)
@websocket_api.async_response
async def ws_instantiate_template(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    try:
        plant = await coord.async_instantiate_template(
            msg["template_id"],
            name=msg.get("name"),
            area_id=msg.get("area_id"),
            area_sqm=float(msg["area_sqm"]) if msg.get("area_sqm") not in (None, "") else None,
            notes=msg.get("notes", ""),
        )
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_input", str(err))
        return
    connection.send_result(msg["id"], {"plant": plant.to_dict(), "dashboard": _build_dashboard_payload(coord)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/save_plant_as_template",
        vol.Required("plant_id"): str,
        vol.Optional("template_name"): str,
        vol.Optional("description", default=""): str,
    }
)
@websocket_api.async_response
async def ws_save_plant_as_template(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    try:
        tpl = await coord.async_save_plant_as_template(
            msg["plant_id"],
            template_name=msg.get("template_name"),
            description=msg.get("description", ""),
        )
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_input", str(err))
        return
    connection.send_result(msg["id"], {"template": tpl.to_dict(), "dashboard": _build_dashboard_payload(coord)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/delete_template",
        vol.Required("template_id"): str,
    }
)
@websocket_api.async_response
async def ws_delete_template(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    await coord.async_delete_custom_template(msg["template_id"])
    connection.send_result(msg["id"], _build_dashboard_payload(coord))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/export_backup"})
@callback
def ws_export_backup(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    connection.send_result(msg["id"], coord.storage.export_backup())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/import_backup",
        vol.Required("payload"): dict,
        vol.Optional("mode", default="merge"): vol.In(("merge", "replace")),
    }
)
@websocket_api.async_response
async def ws_import_backup(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    try:
        counts = await coord.storage.async_import_backup(msg["payload"], mode=msg["mode"])
        await coord.async_refresh()
    except (ValueError, KeyError, TypeError) as err:
        connection.send_error(msg["id"], "invalid_backup", str(err))
        return
    connection.send_result(msg["id"], {"imported": counts, "dashboard": _build_dashboard_payload(coord)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/import_plan_package",
        vol.Optional("payload"): dict,
        vol.Optional("url"): str,
    }
)
@websocket_api.async_response
async def ws_import_plan_package(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return

    payload = msg.get("payload")
    url = (msg.get("url") or "").strip()
    if not payload and url:
        if not url.startswith("https://"):
            connection.send_error(msg["id"], "invalid_url", "Only HTTPS URLs are allowed for plan package imports")
            return
        try:
            session = async_get_clientsession(hass)
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status != 200:
                    connection.send_error(msg["id"], "fetch_failed", f"HTTP {resp.status}")
                    return
                payload = await resp.json(content_type=None)
        except Exception as err:
            connection.send_error(msg["id"], "fetch_failed", str(err))
            return

    if not payload:
        connection.send_error(msg["id"], "invalid_input", "Provide either payload or url")
        return

    try:
        imported = await coord.storage.async_import_plan_package(payload)
    except (ValueError, KeyError, TypeError) as err:
        connection.send_error(msg["id"], "invalid_package", str(err))
        return

    connection.send_result(
        msg["id"],
        {"imported_count": len(imported), "dashboard": _build_dashboard_payload(coord)},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/search_public_plants",
        vol.Required("query"): str,
        vol.Optional("source", default="all"): vol.In(
            ("all", "wikipedia", "openplantdb", "perenual", "openplantbook")
        ),
        vol.Optional("limit", default=8): int,
        vol.Optional("force_refresh_openplantdb", default=False): bool,
        vol.Optional("filter_plants", default=True): bool,
    }
)
@websocket_api.async_response
async def ws_search_public_plants(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    opb_id, opb_secret = coord.openplantbook_credentials
    res = await search_public_sources(
        hass,
        msg["query"],
        source=msg.get("source", "all"),
        language=coord.language,
        perenual_api_key=coord.perenual_api_key,
        openplantbook_client_id=opb_id,
        openplantbook_client_secret=opb_secret,
        limit=max(1, min(30, int(msg.get("limit", 8)))),
        force_refresh_openplantdb=bool(msg.get("force_refresh_openplantdb", False)),
        filter_plants=bool(msg.get("filter_plants", True)),
    )
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/preview_public_plant",
        vol.Required("source"): vol.In(("wikipedia", "openplantdb", "perenual", "openplantbook")),
        vol.Required("source_id"): str,
    }
)
@websocket_api.async_response
async def ws_preview_public_plant(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    opb_id, opb_secret = coord.openplantbook_credentials
    try:
        draft = await preview_public_plant_draft(
            hass,
            msg["source"],
            msg["source_id"],
            language=coord.language,
            perenual_api_key=coord.perenual_api_key,
            openplantbook_client_id=opb_id,
            openplantbook_client_secret=opb_secret,
        )
    except Exception as err:
        connection.send_error(msg["id"], "fetch_failed", str(err))
        return
    connection.send_result(msg["id"], {"draft": draft})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/import_public_plant",
        vol.Required("source"): vol.In(("wikipedia", "openplantdb", "perenual", "openplantbook")),
        vol.Required("source_id"): str,
        vol.Optional("name"): str,
        vol.Optional("area_id"): str,
        vol.Optional("area_sqm"): vol.Any(None, float, int),
    }
)
@websocket_api.async_response
async def ws_import_public_plant(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    opb_id, opb_secret = coord.openplantbook_credentials
    try:
        draft = await preview_public_plant_draft(
            hass,
            msg["source"],
            msg["source_id"],
            language=coord.language,
            perenual_api_key=coord.perenual_api_key,
            openplantbook_client_id=opb_id,
            openplantbook_client_secret=opb_secret,
        )
        target_area = msg.get("area_id") or (coord.storage.areas[0].area_id if coord.storage.areas else "garden")
        plant = await coord.async_upsert_plant(
            {
                "name": (msg.get("name") or "").strip() or draft["name"],
                "plant_type": draft["plant_type"],
                "area_id": target_area,
                "area_sqm": float(msg["area_sqm"]) if msg.get("area_sqm") not in (None, "") else None,
                "notes": draft["notes"],
                "source_template_id": f"{msg['source']}:{msg['source_id']}",
                "rules": draft["rules"],
            }
        )
    except Exception as err:
        connection.send_error(msg["id"], "import_failed", str(err))
        return
    connection.send_result(msg["id"], {"plant": plant.to_dict(), "dashboard": _build_dashboard_payload(coord)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/enrich_plant_rules",
        vol.Required("name"): str,
        vol.Optional("plant_type", default="custom"): vol.Any(None, str),
        vol.Optional("area_id"): vol.Any(None, str),
        vol.Optional("area_sqm"): vol.Any(None, float, int),
        vol.Optional("notes", default=""): vol.Any(None, str),
        vol.Optional("existing_rules"): list,
        vol.Optional("mode", default="replace"): vol.In(("replace", "merge")),
    }
)
@websocket_api.async_response
async def ws_enrich_plant_rules(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coord = _get_coordinator(hass)
    if not coord:
        connection.send_error(msg["id"], "not_configured", "Integration not configured")
        return
    try:
        area_name = coord.get_area_name(msg["area_id"]) if msg.get("area_id") else ""
        sqm = float(msg["area_sqm"]) if msg.get("area_sqm") not in (None, "") else None
        enriched = await enrich_plant_with_openrouter(
            hass,
            api_key=coord.openrouter_api_key,
            model=coord.openrouter_model,
            climate_region=coord.climate_region,
            language=coord.language,
            plant_name=msg["name"],
            plant_type=msg.get("plant_type", "custom"),
            area_name=area_name,
            area_sqm=sqm,
            existing_notes=msg.get("notes", ""),
            default_lead_days=coord.default_lead_days,
        )
        mode = msg.get("mode", "replace")
        existing = msg.get("existing_rules") or []
        final_rules = merge_enriched_rules(existing, enriched["rules"], mode=mode)
    except Exception as err:
        connection.send_error(msg["id"], "enrich_failed", str(err) or type(err).__name__)
        return
    connection.send_result(
        msg["id"],
        {
            "plant_type": enriched["plant_type"],
            "notes": enriched["notes"],
            "rules": final_rules,
            "model_used": enriched.get("model_used", coord.openrouter_model),
        },
    )


def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Register all WebSocket commands idempotently."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("ws_registered"):
        return
    for cmd in (
        ws_get_dashboard,
        ws_get_plant_detail,
        ws_complete_task,
        ws_skip_task,
        ws_delete_history,
        ws_upsert_area,
        ws_delete_area,
        ws_upsert_plant,
        ws_delete_plant,
        ws_instantiate_template,
        ws_save_plant_as_template,
        ws_delete_template,
        ws_export_backup,
        ws_import_backup,
        ws_import_plan_package,
        ws_search_public_plants,
        ws_preview_public_plant,
        ws_import_public_plant,
        ws_enrich_plant_rules,
    ):
        websocket_api.async_register_command(hass, cmd)
    domain_data["ws_registered"] = True
