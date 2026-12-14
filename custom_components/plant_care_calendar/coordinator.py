"""Coordinator managing state, scheduling, ToDo sync, and weather hints."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
from typing import Any, Callable
from uuid import uuid4

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_track_point_in_time, async_track_state_change_event
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    ACTION_COMPLETED,
    ACTION_SKIPPED,
    CONF_CALENDAR_HORIZON_YEARS,
    CONF_CLIMATE_REGION,
    CONF_DEFAULT_LEAD_DAYS,
    CONF_LANGUAGE,
    CONF_OPENPLANTBOOK_CLIENT_ID,
    CONF_OPENPLANTBOOK_CLIENT_SECRET,
    CONF_OPENROUTER_API_KEY,
    CONF_OPENROUTER_MODEL,
    CONF_PERENUAL_API_KEY,
    CONF_PER_PLANT_DEVICES,
    CONF_TEMPERATURE_ENTITY,
    CONF_WEATHER_ENTITY,
    DEFAULT_CALENDAR_HORIZON_YEARS,
    DEFAULT_CLIMATE_REGION,
    DEFAULT_LANGUAGE,
    DEFAULT_LEAD_DAYS,
    DEFAULT_OPENROUTER_MODEL,
    DEFAULT_PER_PLANT_DEVICES,
    DOMAIN,
    OPEN_STATUSES,
    STATUS_COMPLETED,
    STATUS_DUE,
    STATUS_OVERDUE,
    STATUS_SKIPPED,
    STATUS_UPCOMING,
)
from .models import Area, CareRule, CareTask, HistoryEntry, Plant, PlantTemplate
from .scheduler import (
    build_plant_month_matrix,
    compute_all_tasks,
    evaluate_weather_hint,
    format_dosage,
)
from .storage import PlantCareStorage
from .templates_loader import (
    instantiate_plant_from_template,
    load_builtin_templates,
    template_from_plant,
)

_LOGGER = logging.getLogger(__name__)


def merged_entry_config(entry: ConfigEntry) -> dict[str, Any]:
    """Return merged data + options configuration."""
    return {**entry.data, **entry.options}


class PlantCareCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Central runtime coordinator for Plant Care Calendar."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        storage: PlantCareStorage,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(hours=1),
        )
        self.entry = entry
        self.storage = storage
        self.tasks: list[CareTask] = []
        self.open_tasks: list[CareTask] = []
        self.temp_c: float | None = None
        self.weather_state: str | None = None
        self.weather_banner: str = ""
        self._plant_entity_callbacks: list[Callable[[list[Plant]], None]] = []
        self._unsub_listeners: list[Callable[[], None]] = []

    @property
    def language(self) -> str:
        return str(merged_entry_config(self.entry).get(CONF_LANGUAGE, DEFAULT_LANGUAGE))

    @property
    def per_plant_devices(self) -> bool:
        return bool(merged_entry_config(self.entry).get(CONF_PER_PLANT_DEVICES, DEFAULT_PER_PLANT_DEVICES))

    @property
    def default_lead_days(self) -> int:
        return int(merged_entry_config(self.entry).get(CONF_DEFAULT_LEAD_DAYS, DEFAULT_LEAD_DAYS))

    @property
    def calendar_horizon_years(self) -> int:
        return max(1, min(10, int(merged_entry_config(self.entry).get(CONF_CALENDAR_HORIZON_YEARS, DEFAULT_CALENDAR_HORIZON_YEARS))))

    @property
    def horizon_days(self) -> int:
        return self.calendar_horizon_years * 365

    @property
    def perenual_api_key(self) -> str:
        return str(merged_entry_config(self.entry).get(CONF_PERENUAL_API_KEY) or "").strip()

    @property
    def openplantbook_credentials(self) -> tuple[str, str]:
        cfg = merged_entry_config(self.entry)
        return (
            str(cfg.get(CONF_OPENPLANTBOOK_CLIENT_ID) or "").strip(),
            str(cfg.get(CONF_OPENPLANTBOOK_CLIENT_SECRET) or "").strip(),
        )

    @property
    def openrouter_api_key(self) -> str:
        return str(merged_entry_config(self.entry).get(CONF_OPENROUTER_API_KEY) or "").strip()

    @property
    def openrouter_model(self) -> str:
        val = str(merged_entry_config(self.entry).get(CONF_OPENROUTER_MODEL) or "").strip()
        return val or DEFAULT_OPENROUTER_MODEL

    @property
    def climate_region(self) -> str:
        val = str(merged_entry_config(self.entry).get(CONF_CLIMATE_REGION) or "").strip()
        return val or DEFAULT_CLIMATE_REGION

    @property
    def weather_entity(self) -> str | None:
        val = merged_entry_config(self.entry).get(CONF_WEATHER_ENTITY)
        return str(val) if val else None

    @property
    def temperature_entity(self) -> str | None:
        val = merged_entry_config(self.entry).get(CONF_TEMPERATURE_ENTITY)
        return str(val) if val else None

    def register_plant_listener(self, cb: Callable[[list[Plant]], None]) -> None:
        self._plant_entity_callbacks.append(cb)

    def async_setup_listeners(self) -> None:
        """Track weather/temperature entity changes and midnight date rollovers."""
        self.async_teardown_listeners()
        watched = [e for e in (self.weather_entity, self.temperature_entity) if e]
        if watched:
            self._unsub_listeners.append(
                async_track_state_change_event(self.hass, watched, self._handle_watched_state)
            )
        self._schedule_midnight_refresh()

    def async_teardown_listeners(self) -> None:
        for unsub in self._unsub_listeners:
            unsub()
        self._unsub_listeners.clear()

    @callback
    def _handle_watched_state(self, _event: Event) -> None:
        self.hass.async_create_task(self.async_request_refresh())

    def _schedule_midnight_refresh(self) -> None:
        now = dt_util.now()
        next_midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0)

        @callback
        def _on_midnight(_now: datetime) -> None:
            self.hass.async_create_task(self.async_request_refresh())
            self._schedule_midnight_refresh()

        self._unsub_listeners.append(async_track_point_in_time(self.hass, _on_midnight, next_midnight))

    def _read_weather_context(self) -> tuple[float | None, str | None]:
        temp_c: float | None = None
        weather_state: str | None = None

        if self.weather_entity:
            w_state = self.hass.states.get(self.weather_entity)
            if w_state and w_state.state not in ("unknown", "unavailable"):
                weather_state = w_state.state
                attr_temp = w_state.attributes.get("temperature")
                if attr_temp is not None:
                    try:
                        temp_c = float(attr_temp)
                    except (TypeError, ValueError):
                        pass

        if self.temperature_entity:
            t_state = self.hass.states.get(self.temperature_entity)
            if t_state and t_state.state not in ("unknown", "unavailable"):
                try:
                    temp_c = float(t_state.state)
                except (TypeError, ValueError):
                    pass

        return temp_c, weather_state

    async def _async_update_data(self) -> dict[str, Any]:
        """Recompute tasks, weather hints, and summary counts."""
        today = dt_util.now().date()
        self.temp_c, self.weather_state = self._read_weather_context()
        self.weather_banner = (
            evaluate_weather_hint("fertilize", self.temp_c, self.weather_state, self.language)
            or evaluate_weather_hint("scarify", self.temp_c, self.weather_state, self.language)
        )

        self.tasks = compute_all_tasks(
            self.storage.plants,
            self.storage.areas,
            self.storage.history,
            today,
            horizon_days=self.horizon_days,
            temp_c=self.temp_c,
            weather_state=self.weather_state,
            language=self.language,
        )
        self.open_tasks = [t for t in self.tasks if t.status in OPEN_STATUSES]

        for cb in list(self._plant_entity_callbacks):
            cb(self.storage.plants)

        return {
            "today": today.isoformat(),
            "total_tasks": len(self.tasks),
            "open_tasks": len(self.open_tasks),
            "due_count": sum(1 for t in self.open_tasks if t.status in (STATUS_DUE, STATUS_OVERDUE)),
            "overdue_count": sum(1 for t in self.open_tasks if t.status == STATUS_OVERDUE),
        }

    def get_area_name(self, area_id: str) -> str:
        for area in self.storage.areas:
            if area.area_id == area_id:
                return area.name
        return area_id

    def get_plant(self, plant_id: str) -> Plant | None:
        for plant in self.storage.plants:
            if plant.plant_id == plant_id:
                return plant
        return None

    def find_plant(self, plant_id: str | None = None, plant_name: str | None = None) -> Plant | None:
        if plant_id:
            return self.get_plant(plant_id)
        if plant_name:
            needle = plant_name.strip().lower()
            for plant in self.storage.plants:
                if plant.name.lower() == needle:
                    return plant
        return None

    def get_all_templates(self) -> list[PlantTemplate]:
        return [*load_builtin_templates(self.language), *self.storage.custom_templates]

    def query_tasks(
        self,
        *,
        plant_id: str | None = None,
        plant_name: str | None = None,
        area_id: str | None = None,
        area_name: str | None = None,
        care_type: str | None = None,
        status: str = "all",
        days_ahead: int | None = None,
        include_history: bool = False,
    ) -> dict[str, Any]:
        """Filter tasks and optional history for services, Assist, sensors, and UI."""
        resolved_plant = self.find_plant(plant_id, plant_name) if (plant_id or plant_name) else None
        if (plant_id or plant_name) and resolved_plant is None:
            return {"tasks": [], "history": [], "count": 0}

        resolved_area_id = area_id
        if not resolved_area_id and area_name:
            needle = area_name.strip().lower()
            for a in self.storage.areas:
                if a.name.lower() == needle:
                    resolved_area_id = a.area_id
                    break

        today = dt_util.now().date()
        max_date = today + timedelta(days=days_ahead) if days_ahead is not None else None

        filtered: list[dict[str, Any]] = []
        if status != "history":
            for t in self.tasks:
                if resolved_plant and t.plant_id != resolved_plant.plant_id:
                    continue
                if resolved_area_id and t.area_id != resolved_area_id:
                    continue
                if care_type and t.care_type != care_type:
                    continue
                if status == "open" and t.status not in OPEN_STATUSES:
                    continue
                elif status not in ("all", "open") and t.status != status:
                    continue
                if max_date and t.due_date > max_date and t.status != STATUS_OVERDUE:
                    continue
                filtered.append(t.to_dict())

        hist_out: list[dict[str, Any]] = []
        if include_history or status == "history":
            plant_map = {p.plant_id: p for p in self.storage.plants}
            for h in reversed(self.storage.history):
                p = plant_map.get(h.plant_id)
                if resolved_plant and h.plant_id != resolved_plant.plant_id:
                    continue
                if resolved_area_id and (not p or p.area_id != resolved_area_id):
                    continue
                rule_title = h.rule_id
                rule_care_type = "custom"
                if p:
                    for r in p.rules:
                        if r.rule_id == h.rule_id:
                            rule_title = r.title
                            rule_care_type = r.care_type
                            break
                if care_type and rule_care_type != care_type:
                    continue
                hist_out.append(
                    {
                        **h.to_dict(),
                        "plant_name": p.name if p else h.plant_id,
                        "area_name": self.get_area_name(p.area_id) if p else "",
                        "title": rule_title,
                        "care_type": rule_care_type,
                    }
                )

        return {
            "tasks": filtered,
            "history": hist_out,
            "count": len(filtered),
            "weather_hint": self.weather_banner,
        }

    def get_plant_detail(self, plant_id: str, *, year: int | None = None) -> dict[str, Any]:
        """Return full plant details including tasks, 12-month matrix, and history."""
        plant = self.get_plant(plant_id)
        if not plant:
            raise ValueError(f"Unknown plant_id: {plant_id}")
        today = dt_util.now().date()
        area_name = self.get_area_name(plant.area_id)
        plant_tasks = [t.to_dict() for t in self.tasks if t.plant_id == plant_id]
        matrix = build_plant_month_matrix(
            plant,
            area_name,
            self.storage.history,
            today,
            year=year,
            language=self.language,
        )
        rule_map = {r.rule_id: r for r in plant.rules}
        hist = [
            {
                **h.to_dict(),
                "title": rule_map[h.rule_id].title if h.rule_id in rule_map else h.rule_id,
                "care_type": rule_map[h.rule_id].care_type if h.rule_id in rule_map else "custom",
            }
            for h in reversed(self.storage.history)
            if h.plant_id == plant_id
        ]
        rules_enriched = [
            {
                **r.to_dict(),
                "calculated_amount": format_dosage(plant.area_sqm, r.dosage_per_sqm, r.dosage_text),
            }
            for r in plant.rules
        ]
        return {
            "plant": {**plant.to_dict(), "rules": rules_enriched},
            "area_name": area_name,
            "tasks": plant_tasks,
            "month_matrix": matrix,
            "matrix_year": year or today.year,
            "history": hist,
        }

    async def _record_task_action(
        self,
        *,
        action: str,
        task_id: str | None = None,
        plant_id: str | None = None,
        rule_id: str | None = None,
        performed_at: str | None = None,
        amount_used: str = "",
        note: str = "",
    ) -> HistoryEntry:
        matched_task: CareTask | None = None
        if task_id:
            for t in self.tasks:
                if t.task_id == task_id:
                    matched_task = t
                    break
            if matched_task is None and "__" in task_id:
                parts = task_id.split("__")
                if len(parts) >= 2:
                    plant_id = plant_id or parts[0]
                    rule_id = rule_id or parts[1]

        if matched_task:
            plant_id = matched_task.plant_id
            rule_id = matched_task.rule_id
            scheduled_for = matched_task.cycle_key
            if not amount_used and matched_task.calculated_amount:
                amount_used = matched_task.calculated_amount
        else:
            if not plant_id or not rule_id:
                raise ValueError("Specify either task_id or both plant_id and rule_id")
            scheduled_for = ""
            # Match earliest open task for this plant/rule if present
            for t in self.tasks:
                if t.plant_id == plant_id and t.rule_id == rule_id:
                    scheduled_for = t.cycle_key
                    if not amount_used and t.calculated_amount:
                        amount_used = t.calculated_amount
                    break

        performed = performed_at or dt_util.now().date().isoformat()
        # Validate ISO date format
        date.fromisoformat(performed)

        entry = HistoryEntry(
            entry_id=f"hist_{uuid4().hex[:10]}",
            plant_id=plant_id,
            rule_id=rule_id,
            action=action,
            scheduled_for=scheduled_for,
            performed_at=performed,
            amount_used=amount_used if action == ACTION_COMPLETED else "",
            note=note,
        )
        self.storage.history.append(entry)
        await self.storage.async_save()
        await self.async_refresh()
        return entry

    async def async_complete_task(
        self,
        *,
        task_id: str | None = None,
        plant_id: str | None = None,
        rule_id: str | None = None,
        performed_at: str | None = None,
        amount_used: str = "",
        note: str = "",
    ) -> HistoryEntry:
        """Mark a care task as completed and recompute schedules."""
        return await self._record_task_action(
            action=ACTION_COMPLETED,
            task_id=task_id,
            plant_id=plant_id,
            rule_id=rule_id,
            performed_at=performed_at,
            amount_used=amount_used,
            note=note,
        )

    async def async_skip_task(
        self,
        *,
        task_id: str | None = None,
        plant_id: str | None = None,
        rule_id: str | None = None,
        note: str = "",
    ) -> HistoryEntry:
        """Deliberately skip the current care task cycle and schedule the next one."""
        return await self._record_task_action(
            action=ACTION_SKIPPED,
            task_id=task_id,
            plant_id=plant_id,
            rule_id=rule_id,
            note=note,
        )

    async def async_upsert_area(self, data: dict[str, Any]) -> Area:
        area_id = data.get("area_id")
        if area_id:
            for idx, existing in enumerate(self.storage.areas):
                if existing.area_id == area_id:
                    updated = Area.from_dict({**existing.to_dict(), **data})
                    self.storage.areas[idx] = updated
                    await self.storage.async_save()
                    await self.async_refresh()
                    return updated
        new_id = self.storage.unique_slug(data["name"], {a.area_id for a in self.storage.areas})
        area = Area(area_id=new_id, name=str(data["name"]).strip(), icon=str(data.get("icon") or "mdi:sprout"))
        self.storage.areas.append(area)
        await self.storage.async_save()
        await self.async_refresh()
        return area

    async def async_delete_area(self, area_id: str) -> None:
        if len(self.storage.areas) <= 1:
            raise ValueError("At least one area must remain")
        remaining = [a for a in self.storage.areas if a.area_id != area_id]
        if len(remaining) == len(self.storage.areas):
            return
        fallback_id = remaining[0].area_id
        for p in self.storage.plants:
            if p.area_id == area_id:
                p.area_id = fallback_id
        self.storage.areas = remaining
        await self.storage.async_save()
        await self.async_refresh()

    async def async_upsert_plant(self, data: dict[str, Any]) -> Plant:
        today_iso = dt_util.now().date().isoformat()
        plant_id = data.get("plant_id")
        raw_rules = []
        for idx, r in enumerate(data.get("rules") or [], start=1):
            r_dict = dict(r)
            if not r_dict.get("rule_id"):
                r_dict["rule_id"] = f"rule_{uuid4().hex[:8]}_{idx}"
            if not r_dict.get("anchor_date"):
                r_dict["anchor_date"] = today_iso
            raw_rules.append(r_dict)

        if plant_id:
            for idx, existing in enumerate(self.storage.plants):
                if existing.plant_id == plant_id:
                    merged = {**existing.to_dict(), **data, "rules": raw_rules if "rules" in data else [r.to_dict() for r in existing.rules]}
                    updated = Plant.from_dict(merged)
                    self.storage.plants[idx] = updated
                    await self.storage.async_save()
                    await self.async_refresh()
                    return updated

        new_id = self.storage.unique_slug(data["name"], {p.plant_id for p in self.storage.plants})
        plant = Plant.from_dict({**data, "plant_id": new_id, "rules": raw_rules})
        self.storage.plants.append(plant)
        await self.storage.async_save()
        await self.async_refresh()
        return plant

    async def async_delete_plant(self, plant_id: str) -> None:
        self.storage.plants = [p for p in self.storage.plants if p.plant_id != plant_id]
        self.storage.history = [h for h in self.storage.history if h.plant_id != plant_id]
        await self.storage.async_save()

        # Remove per-plant HA device & entities cleanly
        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)
        device = dev_reg.async_get_device(identifiers={(DOMAIN, f"plant_{plant_id}")})
        if device:
            for ent in er.async_entries_for_device(ent_reg, device.id, include_disabled_entities=True):
                ent_reg.async_remove(ent.entity_id)
            dev_reg.async_remove_device(device.id)

        await self.async_refresh()

    async def async_instantiate_template(
        self,
        template_id: str,
        *,
        name: str | None = None,
        area_id: str | None = None,
        area_sqm: float | None = None,
        notes: str = "",
    ) -> Plant:
        templates = {t.template_id: t for t in self.get_all_templates()}
        tpl = templates.get(template_id)
        if not tpl:
            raise ValueError(f"Unknown template_id: {template_id}")
        target_area = area_id or (self.storage.areas[0].area_id if self.storage.areas else "garden")
        plant = instantiate_plant_from_template(
            tpl,
            name=name,
            area_id=target_area,
            area_sqm=area_sqm,
            notes=notes,
            anchor_date=dt_util.now().date().isoformat(),
        )
        plant.plant_id = self.storage.unique_slug(plant.name, {p.plant_id for p in self.storage.plants})
        self.storage.plants.append(plant)
        await self.storage.async_save()
        await self.async_refresh()
        return plant

    async def async_save_plant_as_template(
        self,
        plant_id: str,
        *,
        template_name: str | None = None,
        description: str = "",
    ) -> PlantTemplate:
        plant = self.get_plant(plant_id)
        if not plant:
            raise ValueError(f"Unknown plant_id: {plant_id}")
        tpl = template_from_plant(plant, template_name=template_name, description=description)
        self.storage.custom_templates.append(tpl)
        await self.storage.async_save()
        return tpl

    async def async_delete_custom_template(self, template_id: str) -> None:
        self.storage.custom_templates = [
            t for t in self.storage.custom_templates if t.template_id != template_id
        ]
        await self.storage.async_save()

    async def async_delete_history_entry(self, entry_id: str) -> None:
        self.storage.history = [h for h in self.storage.history if h.entry_id != entry_id]
        await self.storage.async_save()
        await self.async_refresh()
