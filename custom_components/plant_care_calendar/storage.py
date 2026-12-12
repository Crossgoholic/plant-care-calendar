"""Persistent JSON storage via Home Assistant's Store helper."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import slugify

from .const import DOMAIN, STORAGE_VERSION
from .models import Area, HistoryEntry, Plant, PlantTemplate
from .templates_loader import parse_plan_package


def _default_areas(language: str) -> list[Area]:
    if language.lower().startswith("de"):
        return [
            Area(area_id="hauptgarten", name="Hauptgarten", icon="mdi:grass"),
            Area(area_id="vorgarten", name="Vorgarten", icon="mdi:flower-tulip"),
            Area(area_id="terrasse", name="Terrasse", icon="mdi:flower"),
            Area(area_id="innenbereich", name="Innenbereich", icon="mdi:sofa"),
        ]
    return [
        Area(area_id="main_garden", name="Main Garden", icon="mdi:grass"),
        Area(area_id="front_yard", name="Front Yard", icon="mdi:flower-tulip"),
        Area(area_id="patio", name="Patio", icon="mdi:flower"),
        Area(area_id="indoor", name="Indoor", icon="mdi:sofa"),
    ]


class PlantCareStorage:
    """Async Store wrapper holding areas, plants, custom templates, and history."""

    def __init__(self, hass: HomeAssistant, entry_id: str, language: str = "de") -> None:
        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORAGE_VERSION,
            f"{DOMAIN}.{entry_id}",
        )
        self._language = language
        self.areas: list[Area] = []
        self.plants: list[Plant] = []
        self.history: list[HistoryEntry] = []
        self.custom_templates: list[PlantTemplate] = []

    async def async_load(self) -> None:
        """Load persisted data or seed default areas on first startup."""
        raw = await self._store.async_load()
        if not raw:
            self.areas = _default_areas(self._language)
            self.plants = []
            self.history = []
            self.custom_templates = []
            await self.async_save()
            return

        self.areas = [Area.from_dict(a) for a in raw.get("areas") or []]
        if not self.areas:
            self.areas = _default_areas(self._language)
        self.plants = [Plant.from_dict(p) for p in raw.get("plants") or []]
        self.history = [HistoryEntry.from_dict(h) for h in raw.get("history") or []]
        self.custom_templates = [
            PlantTemplate.from_dict(t, is_builtin=False)
            for t in raw.get("custom_templates") or []
        ]

    async def async_save(self) -> None:
        """Persist current state atomically."""
        await self._store.async_save(
            {
                "areas": [a.to_dict() for a in self.areas],
                "plants": [p.to_dict() for p in self.plants],
                "history": [h.to_dict() for h in self.history],
                "custom_templates": [t.to_dict() for t in self.custom_templates],
            }
        )

    def unique_slug(self, base: str, existing_ids: set[str]) -> str:
        """Generate a unique slug identifier."""
        candidate = slugify(base) or f"item_{uuid4().hex[:6]}"
        if candidate not in existing_ids:
            return candidate
        i = 2
        while f"{candidate}_{i}" in existing_ids:
            i += 1
        return f"{candidate}_{i}"

    def export_backup(self) -> dict[str, Any]:
        """Serialize complete user configuration and history for JSON backup."""
        return {
            "schema_version": STORAGE_VERSION,
            "exported_at": date.today().isoformat(),
            "areas": [a.to_dict() for a in self.areas],
            "plants": [p.to_dict() for p in self.plants],
            "history": [h.to_dict() for h in self.history],
            "custom_templates": [t.to_dict() for t in self.custom_templates],
        }

    async def async_import_backup(self, payload: dict[str, Any], *, mode: str = "merge") -> dict[str, int]:
        """Restore or merge a JSON backup payload."""
        if not isinstance(payload, dict) or not isinstance(payload.get("plants"), list):
            raise ValueError("Invalid backup JSON: expected object with 'plants' list")

        imp_areas = [Area.from_dict(a) for a in payload.get("areas") or []]
        imp_plants = [Plant.from_dict(p) for p in payload.get("plants") or []]
        imp_history = [HistoryEntry.from_dict(h) for h in payload.get("history") or []]
        imp_templates = [
            PlantTemplate.from_dict(t, is_builtin=False)
            for t in payload.get("custom_templates") or []
        ]

        if mode == "replace":
            self.areas = imp_areas or _default_areas(self._language)
            self.plants = imp_plants
            self.history = imp_history
            self.custom_templates = imp_templates
        else:
            area_map = {a.area_id: a for a in self.areas}
            for a in imp_areas:
                area_map[a.area_id] = a
            self.areas = list(area_map.values())

            plant_map = {p.plant_id: p for p in self.plants}
            for p in imp_plants:
                plant_map[p.plant_id] = p
            self.plants = list(plant_map.values())

            hist_map = {h.entry_id: h for h in self.history}
            for h in imp_history:
                hist_map[h.entry_id] = h
            self.history = list(hist_map.values())

            tpl_map = {t.template_id: t for t in self.custom_templates}
            for t in imp_templates:
                tpl_map[t.template_id] = t
            self.custom_templates = list(tpl_map.values())

        await self.async_save()
        return {
            "areas": len(imp_areas),
            "plants": len(imp_plants),
            "history": len(imp_history),
            "custom_templates": len(imp_templates),
        }

    async def async_import_plan_package(self, payload: dict[str, Any]) -> list[PlantTemplate]:
        """Import a JSON plan package into custom_templates."""
        imported = parse_plan_package(payload)
        tpl_map = {t.template_id: t for t in self.custom_templates}
        for tpl in imported:
            tpl_map[tpl.template_id] = tpl
        self.custom_templates = list(tpl_map.values())
        await self.async_save()
        return imported
