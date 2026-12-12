"""Domain data models for Plant Care Calendar."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from .const import (
    ACTION_COMPLETED,
    SCHEDULE_SEASONAL,
    WINDOW_DISPLAY_SPAN,
)


@dataclass(slots=True)
class Area:
    """Named garden or indoor location grouping plants."""

    area_id: str
    name: str
    icon: str = "mdi:sprout"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Area:
        return cls(
            area_id=str(data["area_id"]),
            name=str(data["name"]),
            icon=str(data.get("icon") or "mdi:sprout"),
        )


@dataclass(slots=True)
class CareRule:
    """Recurring care rule attached to a plant or lawn."""

    rule_id: str
    care_type: str
    title: str
    schedule_mode: str = SCHEDULE_SEASONAL
    months: list[int] = field(default_factory=list)
    preferred_day: int = 1
    window_display: str = WINDOW_DISPLAY_SPAN
    repeat_years: int = 1
    interval_days: int | None = None
    active_months: list[int] = field(default_factory=lambda: list(range(1, 13)))
    anchor_date: str | None = None
    lead_days: int = 7
    product: str = ""
    dosage_per_sqm: float | None = None
    dosage_text: str = ""
    notes: str = ""
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CareRule:
        months = [int(m) for m in data.get("months") or [] if 1 <= int(m) <= 12]
        active = [int(m) for m in data.get("active_months") or list(range(1, 13)) if 1 <= int(m) <= 12]
        if not active:
            active = list(range(1, 13))
        dosage_raw = data.get("dosage_per_sqm")
        interval_raw = data.get("interval_days")
        return cls(
            rule_id=str(data["rule_id"]),
            care_type=str(data.get("care_type") or "custom"),
            title=str(data["title"]),
            schedule_mode=str(data.get("schedule_mode") or SCHEDULE_SEASONAL),
            months=sorted(set(months)),
            preferred_day=max(1, min(28, int(data.get("preferred_day") or 1))),
            window_display=str(data.get("window_display") or WINDOW_DISPLAY_SPAN),
            repeat_years=max(1, min(10, int(data.get("repeat_years") or 1))),
            interval_days=int(interval_raw) if interval_raw not in (None, "") else None,
            active_months=sorted(set(active)),
            anchor_date=str(data["anchor_date"]) if data.get("anchor_date") else None,
            lead_days=max(0, int(data.get("lead_days") if data.get("lead_days") is not None else 7)),
            product=str(data.get("product") or ""),
            dosage_per_sqm=float(dosage_raw) if dosage_raw not in (None, "") else None,
            dosage_text=str(data.get("dosage_text") or ""),
            notes=str(data.get("notes") or ""),
            enabled=bool(data.get("enabled", True)),
        )


@dataclass(slots=True)
class Plant:
    """An individually managed plant, hedge, tree, bed, or lawn area."""

    plant_id: str
    name: str
    plant_type: str = "custom"
    area_id: str = "garden"
    area_sqm: float | None = None
    notes: str = ""
    source_template_id: str | None = None
    rules: list[CareRule] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plant_id": self.plant_id,
            "name": self.name,
            "plant_type": self.plant_type,
            "area_id": self.area_id,
            "area_sqm": self.area_sqm,
            "notes": self.notes,
            "source_template_id": self.source_template_id,
            "rules": [r.to_dict() for r in self.rules],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Plant:
        area_sqm_raw = data.get("area_sqm")
        return cls(
            plant_id=str(data["plant_id"]),
            name=str(data["name"]),
            plant_type=str(data.get("plant_type") or "custom"),
            area_id=str(data.get("area_id") or "garden"),
            area_sqm=float(area_sqm_raw) if area_sqm_raw not in (None, "") else None,
            notes=str(data.get("notes") or ""),
            source_template_id=data.get("source_template_id"),
            rules=[CareRule.from_dict(r) for r in data.get("rules") or []],
        )


@dataclass(slots=True)
class HistoryEntry:
    """Recorded completion or deliberate skip of a care rule."""

    entry_id: str
    plant_id: str
    rule_id: str
    action: str = ACTION_COMPLETED
    scheduled_for: str = ""
    performed_at: str = ""
    amount_used: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HistoryEntry:
        return cls(
            entry_id=str(data["entry_id"]),
            plant_id=str(data["plant_id"]),
            rule_id=str(data["rule_id"]),
            action=str(data.get("action") or ACTION_COMPLETED),
            scheduled_for=str(data.get("scheduled_for") or ""),
            performed_at=str(data.get("performed_at") or date.today().isoformat()),
            amount_used=str(data.get("amount_used") or ""),
            note=str(data.get("note") or ""),
        )


@dataclass(slots=True)
class PlantTemplate:
    """Reusable plant care profile stored in the library or custom presets."""

    template_id: str
    name: str
    plant_type: str
    description: str = ""
    default_area_sqm: float | None = None
    is_builtin: bool = True
    rules: list[CareRule] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "template_id": self.template_id,
            "name": self.name,
            "plant_type": self.plant_type,
            "description": self.description,
            "default_area_sqm": self.default_area_sqm,
            "is_builtin": self.is_builtin,
            "rules": [r.to_dict() for r in self.rules],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, is_builtin: bool = False) -> PlantTemplate:
        sqm_raw = data.get("default_area_sqm")
        return cls(
            template_id=str(data["template_id"]),
            name=str(data["name"]),
            plant_type=str(data.get("plant_type") or "custom"),
            description=str(data.get("description") or ""),
            default_area_sqm=float(sqm_raw) if sqm_raw not in (None, "") else None,
            is_builtin=bool(data.get("is_builtin", is_builtin)),
            rules=[CareRule.from_dict(r) for r in data.get("rules") or []],
        )


@dataclass(slots=True)
class CareTask:
    """Computed concrete care task instance for calendar, ToDo, sensors, and UI."""

    task_id: str
    plant_id: str
    plant_name: str
    plant_type: str
    area_id: str
    area_name: str
    rule_id: str
    care_type: str
    title: str
    status: str
    due_date: date
    window_start: date
    window_end: date
    cycle_key: str
    days_until_due: int
    schedule_mode: str
    product: str = ""
    calculated_amount: str = ""
    notes: str = ""
    weather_hint: str = ""

    @property
    def summary(self) -> str:
        """Formatted task title including area and plant name."""
        return f"[{self.area_name}] {self.plant_name}: {self.title}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "plant_id": self.plant_id,
            "plant_name": self.plant_name,
            "plant_type": self.plant_type,
            "area_id": self.area_id,
            "area_name": self.area_name,
            "rule_id": self.rule_id,
            "care_type": self.care_type,
            "title": self.title,
            "summary": self.summary,
            "status": self.status,
            "due_date": self.due_date.isoformat(),
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
            "cycle_key": self.cycle_key,
            "days_until_due": self.days_until_due,
            "schedule_mode": self.schedule_mode,
            "product": self.product,
            "calculated_amount": self.calculated_amount,
            "notes": self.notes,
            "weather_hint": self.weather_hint,
        }
