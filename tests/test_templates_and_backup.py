"""Tests for built-in template library, independent copies, plan packages, and backups."""

from __future__ import annotations

from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import frame

from custom_components.plant_care_calendar.const import ACTION_COMPLETED
from custom_components.plant_care_calendar.models import HistoryEntry
from custom_components.plant_care_calendar.storage import PlantCareStorage
from custom_components.plant_care_calendar.templates_loader import (
    instantiate_plant_from_template,
    load_builtin_templates,
    parse_plan_package,
    template_from_plant,
)


def test_builtin_templates_load_and_instantiate_independently() -> None:
    """Built-in DE/EN templates validate and produce independent Plant copies."""
    de_tpls = load_builtin_templates("de")
    en_tpls = load_builtin_templates("en")
    assert len(de_tpls) >= 15
    assert len(en_tpls) >= 3

    lawn = next(t for t in de_tpls if t.template_id == "lawn_sport")
    care_types = {r.care_type for r in lawn.rules}
    assert {"fertilize", "scarify", "topdress_sand", "lime", "overseed"}.issubset(care_types)

    plant = instantiate_plant_from_template(
        lawn,
        name="Mein Vorgartenrasen",
        area_id="vorgarten",
        area_sqm=120.0,
        anchor_date="2026-04-01",
    )
    assert plant.name == "Mein Vorgartenrasen"
    assert plant.area_sqm == 120.0
    assert len(plant.rules) == len(lawn.rules)

    # Mutating instantiated plant rules does not mutate template
    plant.rules[0].title = "Geändert"
    assert lawn.rules[0].title != "Geändert"

    # Saving back as custom template preserves customized rules
    custom = template_from_plant(plant, template_name="Mein Rasen-Profil")
    assert not custom.is_builtin
    assert custom.rules[0].title == "Geändert"


def test_plan_package_validation() -> None:
    """Plan package parser accepts valid schemas and rejects malformed payloads."""
    pkg = {
        "templates": [
            {
                "name": "Buchsbaum",
                "plant_type": "shrub",
                "rules": [
                    {
                        "care_type": "prune",
                        "title": "Formschnitt",
                        "schedule_mode": "seasonal_windows",
                        "months": [5, 9],
                    }
                ],
            }
        ]
    }
    parsed = parse_plan_package(pkg)
    assert len(parsed) == 1
    assert parsed[0].rules[0].months == [5, 9]

    with pytest.raises(ValueError):
        parse_plan_package({"bad": []})


async def test_storage_backup_roundtrip_and_plan_package(tmp_path: Path) -> None:
    """Verify backup export/import (merge & replace) and plan-package persistence."""
    hass = HomeAssistant(str(tmp_path))
    frame.async_setup(hass)
    try:
        storage = PlantCareStorage(hass, "entry_test", language="de")
        await storage.async_load()
        assert len(storage.areas) >= 4

        lawn = next(t for t in load_builtin_templates("de") if t.template_id == "lawn_sport")
        p1 = instantiate_plant_from_template(lawn, name="Rasen 1", area_id=storage.areas[0].area_id, area_sqm=100.0)
        p1.plant_id = "rasen_1"
        storage.plants.append(p1)
        storage.history.append(
            HistoryEntry(
                entry_id="h1",
                plant_id="rasen_1",
                rule_id=p1.rules[0].rule_id,
                action=ACTION_COMPLETED,
                performed_at="2026-04-10",
                amount_used="3.5 kg",
            )
        )
        await storage.async_save()

        backup = storage.export_backup()
        assert len(backup["plants"]) == 1
        assert len(backup["history"]) == 1

        # Replace with empty plants, then merge original backup back
        await storage.async_import_backup({"areas": [], "plants": [], "history": []}, mode="replace")
        assert len(storage.plants) == 0
        await storage.async_import_backup(backup, mode="merge")
        assert len(storage.plants) == 1
        assert len(storage.history) == 1

        # Import plan package
        imported = await storage.async_import_plan_package(
            {"templates": [{"name": "Olivenbaum", "plant_type": "tree", "rules": []}]}
        )
        assert len(imported) == 1
        assert any(t.name == "Olivenbaum" for t in storage.custom_templates)
    finally:
        await hass.async_stop()
