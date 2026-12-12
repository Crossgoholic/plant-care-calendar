"""Loader for curated built-in plant & lawn templates and plan-package schemas."""

from __future__ import annotations

from functools import lru_cache
import json
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

from .models import CareRule, Plant, PlantTemplate

DATA_DIR = Path(__file__).parent / "data"


@lru_cache(maxsize=4)
def _load_builtin_raw(lang: str) -> tuple[dict[str, Any], ...]:
    path = DATA_DIR / f"templates_{lang}.json"
    if not path.exists():
        path = DATA_DIR / "templates_de.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    return tuple(raw.get("templates", []))


def load_builtin_templates(language: str = "de") -> list[PlantTemplate]:
    """Load curated built-in plant & lawn templates for the selected language."""
    lang = "de" if language.lower().startswith("de") else "en"
    return [PlantTemplate.from_dict(item, is_builtin=True) for item in _load_builtin_raw(lang)]


def instantiate_plant_from_template(
    template: PlantTemplate,
    *,
    name: str | None = None,
    area_id: str = "garden",
    area_sqm: float | None = None,
    notes: str = "",
    anchor_date: str | None = None,
) -> Plant:
    """Create an independent Plant copy from a PlantTemplate with fresh rule IDs."""
    today_iso = anchor_date or date.today().isoformat()
    copied_rules: list[CareRule] = []
    for idx, src in enumerate(template.rules, start=1):
        rule_dict = src.to_dict()
        rule_dict["rule_id"] = f"rule_{uuid4().hex[:8]}_{idx}"
        if not rule_dict.get("anchor_date"):
            rule_dict["anchor_date"] = today_iso
        copied_rules.append(CareRule.from_dict(rule_dict))

    return Plant(
        plant_id=f"plant_{uuid4().hex[:10]}",
        name=name.strip() if name and name.strip() else template.name,
        plant_type=template.plant_type,
        area_id=area_id,
        area_sqm=area_sqm if area_sqm is not None else template.default_area_sqm,
        notes=notes or template.description,
        source_template_id=template.template_id,
        rules=copied_rules,
    )


def template_from_plant(plant: Plant, *, template_name: str | None = None, description: str = "") -> PlantTemplate:
    """Save an existing configured Plant as a reusable custom PlantTemplate."""
    copied_rules = [CareRule.from_dict({**r.to_dict(), "rule_id": f"tpl_rule_{i+1}"}) for i, r in enumerate(plant.rules)]
    return PlantTemplate(
        template_id=f"custom_tpl_{uuid4().hex[:8]}",
        name=(template_name or plant.name).strip(),
        plant_type=plant.plant_type,
        description=description or plant.notes,
        default_area_sqm=plant.area_sqm,
        is_builtin=False,
        rules=copied_rules,
    )


def parse_plan_package(payload: dict[str, Any]) -> list[PlantTemplate]:
    """Validate and parse an imported JSON plan-package into PlantTemplate objects."""
    if not isinstance(payload, dict) or not isinstance(payload.get("templates"), list):
        raise ValueError("Invalid plan package: expected JSON object with 'templates' list")
    parsed: list[PlantTemplate] = []
    for idx, raw in enumerate(payload["templates"]):
        if not isinstance(raw, dict) or not raw.get("name"):
            raise ValueError(f"Invalid template entry at index {idx}")
        tpl_data = dict(raw)
        if not tpl_data.get("template_id"):
            tpl_data["template_id"] = f"pkg_{uuid4().hex[:8]}_{idx}"
        for r_idx, rule in enumerate(tpl_data.get("rules") or []):
            if not rule.get("rule_id"):
                rule["rule_id"] = f"r_{r_idx + 1}"
        parsed.append(PlantTemplate.from_dict(tpl_data, is_builtin=False))
    return parsed
