"""Integration tests for HA ConfigFlow, Calendar, ToDo sync, Sensors, Services, and WebSocket API."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from types import MappingProxyType

from homeassistant import config_entries
from homeassistant.components.todo import TodoItem, TodoItemStatus
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import frame
from homeassistant.util import dt as dt_util

from custom_components.plant_care_calendar.calendar import PlantCareCalendarEntity
from custom_components.plant_care_calendar.config_flow import (
    PlantCareCalendarConfigFlow,
    PlantCareCalendarOptionsFlow,
)
from custom_components.plant_care_calendar.const import (
    CONF_DEFAULT_LEAD_DAYS,
    CONF_LANGUAGE,
    CONF_PER_PLANT_DEVICES,
    CONF_TEMPERATURE_ENTITY,
    CONF_TITLE,
    DOMAIN,
    SERVICE_COMPLETE_TASK,
    SERVICE_GET_TASKS,
    SERVICE_SKIP_TASK,
)
from custom_components.plant_care_calendar.coordinator import PlantCareCoordinator
from custom_components.plant_care_calendar.sensor import async_setup_entry as async_setup_sensors
from custom_components.plant_care_calendar.services import async_register_services
from custom_components.plant_care_calendar.storage import PlantCareStorage
from custom_components.plant_care_calendar.todo import PlantCareTodoListEntity
from custom_components.plant_care_calendar.websocket_api import (
    ws_complete_task,
    ws_export_backup,
    ws_get_dashboard,
    ws_get_plant_detail,
    ws_import_backup,
    ws_instantiate_template,
    ws_skip_task,
)


def _make_entry(entry_id: str = "pcc_1", data: dict | None = None) -> ConfigEntry:
    return ConfigEntry(
        version=1,
        minor_version=1,
        domain=DOMAIN,
        title="Pflanzenpflege",
        data=data
        or {
            CONF_TITLE: "Pflanzenpflege",
            CONF_LANGUAGE: "de",
            CONF_PER_PLANT_DEVICES: True,
            CONF_DEFAULT_LEAD_DAYS: 7,
            CONF_TEMPERATURE_ENTITY: "sensor.aussentemp",
        },
        options={},
        source="user",
        entry_id=entry_id,
        unique_id=DOMAIN,
        discovery_keys=MappingProxyType({}),
        subentries_data=None,
    )


class _FakeWSConnection:
    def __init__(self) -> None:
        self.results: list[tuple[int, dict]] = []
        self.errors: list[tuple[int, str, str]] = []

    def send_result(self, msg_id: int, payload: dict) -> None:
        self.results.append((msg_id, payload))

    def send_error(self, msg_id: int, code: str, message: str) -> None:
        self.errors.append((msg_id, code, message))


async def test_config_and_options_flow(tmp_path: Path) -> None:
    """Verify ConfigFlow and OptionsFlow produce valid config entries."""
    hass = HomeAssistant(str(tmp_path))
    frame.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    try:
        flow = PlantCareCalendarConfigFlow()
        flow.hass = hass
        flow.context = {"source": "user"}
        form = await flow.async_step_user()
        assert form["type"] == "form"

        created = await flow.async_step_user(
            {
                CONF_TITLE: "Gartenpflege",
                CONF_LANGUAGE: "de",
                CONF_PER_PLANT_DEVICES: True,
                CONF_DEFAULT_LEAD_DAYS: 5,
            }
        )
        assert created["type"] == "create_entry"
        assert created["title"] == "Gartenpflege"

        entry = _make_entry(data=created["data"])
        opt_flow = PlantCareCalendarOptionsFlow(entry)
        opt_form = await opt_flow.async_step_init()
        assert opt_form["type"] == "form"
        opt_saved = await opt_flow.async_step_init(
            {
                CONF_LANGUAGE: "de",
                CONF_PER_PLANT_DEVICES: False,
                CONF_DEFAULT_LEAD_DAYS: 10,
            }
        )
        assert opt_saved["type"] == "create_entry"
        assert opt_saved["data"][CONF_PER_PLANT_DEVICES] is False
    finally:
        await hass.async_stop()


async def test_calendar_todo_sensors_services_and_ws_end_to_end(tmp_path: Path) -> None:
    """Exercise full lifecycle: plant creation, ToDo completion, calendar events, per-plant sensors, services, and WS."""
    hass = HomeAssistant(str(tmp_path))
    frame.async_setup(hass)
    try:
        hass.states.async_set("sensor.aussentemp", "0.8", {"unit_of_measurement": "°C"})
        entry = _make_entry()
        storage = PlantCareStorage(hass, entry.entry_id, language="de")
        await storage.async_load()
        coord = PlantCareCoordinator(hass, entry, storage)
        hass.data[DOMAIN] = {"entries": {entry.entry_id: coord}}
        async_register_services(hass)

        # Create a plant with a rule due today and a lawn from template
        today = dt_util.now().date()
        await coord.async_upsert_plant(
            {
                "name": "Bauernhortensie",
                "plant_type": "shrub",
                "area_id": "vorgarten",
                "rules": [
                    {
                        "rule_id": "fert_now",
                        "care_type": "fertilize",
                        "title": "Hortensien düngen",
                        "schedule_mode": "interval",
                        "interval_days": 30,
                        "active_months": list(range(1, 13)),
                        "anchor_date": today.isoformat(),
                        "lead_days": 7,
                        "product": "Hortensiendünger",
                        "dosage_text": "50 g",
                    }
                ],
            }
        )
        await coord.async_refresh()

        # Global + per-plant sensors
        sensors = []
        await async_setup_sensors(hass, entry, sensors.extend)
        # 3 global + 2 for Bauernhortensie
        assert len(sensors) == 5
        by_eid = {s.entity_id: s for s in sensors}
        assert by_eid["sensor.pflanzenpflege_faellige_aufgaben"].native_value == 1
        assert by_eid["sensor.bauernhortensie_naechste_aufgabe"].native_value == "Hortensien düngen"
        assert "Frostgefahr" in by_eid["sensor.bauernhortensie_naechste_aufgabe"].extra_state_attributes["weather_hint"]

        # Adding a second plant dynamically registers its new sensors!
        await coord.async_instantiate_template(
            "lawn_sport",
            name="Spielrasen",
            area_id="hauptgarten",
            area_sqm=200.0,
        )
        assert len(sensors) == 7
        by_eid = {s.entity_id: s for s in sensors}
        assert "sensor.spielrasen_naechste_aufgabe" in by_eid

        # Calendar entity returns events in the next 365 days
        cal = PlantCareCalendarEntity(coord, entry)
        events = await cal.async_get_events(
            hass,
            datetime.combine(today, datetime.min.time()),
            datetime.combine(today + timedelta(days=365), datetime.max.time()),
        )
        assert any("Bauernhortensie" in ev.summary for ev in events)
        assert any("Spielrasen" in ev.summary for ev in events)

        # ToDo entity shows open task and completes it bidirectionally
        todo = PlantCareTodoListEntity(coord, entry)
        items = todo.todo_items
        hort_item = next(i for i in items if "Bauernhortensie" in (i.summary or ""))
        assert hort_item.uid is not None
        await todo.async_update_todo_item(TodoItem(uid=hort_item.uid, status=TodoItemStatus.COMPLETED))
        assert len(storage.history) == 1
        # Next due date pushed +30 days
        new_hort = coord.query_tasks(plant_name="Bauernhortensie", status="all", include_history=True)
        assert len(new_hort["history"]) == 1
        assert new_hort["tasks"][0]["due_date"] == (today + timedelta(days=30)).isoformat()

        # Service get_tasks with plant filter & complete/skip services
        resp = await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_TASKS,
            {"plant_name": "Spielrasen", "status": "all", "include_history": False},
            blocking=True,
            return_response=True,
        )
        assert resp is not None
        assert resp["count"] >= 1
        assert all(t["plant_name"] == "Spielrasen" for t in resp["tasks"])

        first_lawn_task_id = resp["tasks"][0]["task_id"]
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SKIP_TASK,
            {"task_id": first_lawn_task_id, "note": "Per Service übersprungen"},
            blocking=True,
        )
        assert storage.history[-1].action == "skipped"

        await hass.services.async_call(
            DOMAIN,
            SERVICE_COMPLETE_TASK,
            {"plant_id": "spielrasen", "rule_id": coord.get_plant("spielrasen").rules[1].rule_id, "note": "Per Service"},
            blocking=True,
        )
        assert storage.history[-1].action == "completed"

        # WebSocket API roundtrip
        conn = _FakeWSConnection()
        ws_get_dashboard(hass, conn, {"id": 1, "type": f"{DOMAIN}/get_dashboard"})
        assert conn.results[-1][1]["counts"]["plants"] == 2

        ws_get_plant_detail(hass, conn, {"id": 2, "type": f"{DOMAIN}/get_plant_detail", "plant_id": "spielrasen"})
        assert len(conn.results[-1][1]["month_matrix"]) == len(coord.get_plant("spielrasen").rules)

        await ws_instantiate_template.__wrapped__(
            hass,
            conn,
            {"id": 3, "type": f"{DOMAIN}/instantiate_template", "template_id": "rose_shrub", "name": "Kletterrose"},
        )
        assert conn.results[-1][1]["plant"]["name"] == "Kletterrose"

        ws_export_backup(hass, conn, {"id": 4, "type": f"{DOMAIN}/export_backup"})
        backup = conn.results[-1][1]
        assert len(backup["plants"]) == 3

        await ws_import_backup.__wrapped__(
            hass,
            conn,
            {"id": 5, "type": f"{DOMAIN}/import_backup", "payload": backup, "mode": "replace"},
        )
        assert conn.results[-1][1]["imported"]["plants"] == 3
        assert not conn.errors
    finally:
        await hass.async_stop()
