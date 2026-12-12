"""Pure-Python scheduling, dosage, weather hint, and matrix engine."""

from __future__ import annotations

import calendar as py_calendar
from datetime import date, timedelta
from typing import Any

from .const import (
    ACTION_COMPLETED,
    ACTION_SKIPPED,
    OPEN_STATUSES,
    SCHEDULE_INTERVAL,
    SCHEDULE_SEASONAL,
    STATUS_COMPLETED,
    STATUS_DUE,
    STATUS_OVERDUE,
    STATUS_SCHEDULED,
    STATUS_SKIPPED,
    STATUS_UPCOMING,
    WINDOW_DISPLAY_TARGET_DAY,
)
from .models import Area, CareRule, CareTask, HistoryEntry, Plant


def format_dosage(
    area_sqm: float | None,
    dosage_per_sqm: float | None,
    dosage_text: str = "",
) -> str:
    """Compute total dosage from area and g/m², or fall back to dosage_text."""
    if area_sqm is not None and area_sqm > 0 and dosage_per_sqm is not None and dosage_per_sqm > 0:
        grams = area_sqm * dosage_per_sqm
        if grams >= 1000:
            kg = grams / 1000.0
            amount = f"{kg:.2f}".rstrip("0").rstrip(".")
            return f"{amount} kg ({dosage_per_sqm:g} g/m² × {area_sqm:g} m²)"
        return f"{round(grams):d} g ({dosage_per_sqm:g} g/m² × {area_sqm:g} m²)"
    return dosage_text.strip()


def evaluate_weather_hint(
    care_type: str,
    temp_c: float | None,
    weather_state: str | None,
    language: str = "de",
) -> str:
    """Return a non-blocking advisory weather/frost hint for a care type."""
    w = (weather_state or "").lower()
    is_de = language.lower().startswith("de")

    if temp_c is not None and temp_c < 2.0:
        if care_type in {"fertilize", "prune", "scarify", "topdress_sand", "overseed", "water"}:
            return (
                f"Frostgefahr ({temp_c:.1f} °C) – Maßnahme möglichst frostfrei durchführen"
                if is_de
                else f"Frost risk ({temp_c:.1f} °C) – wait for frost-free conditions"
            )
    if temp_c is not None and temp_c > 28.0:
        if care_type in {"fertilize", "prune", "scarify", "overseed"}:
            return (
                f"Hitzehinweis ({temp_c:.1f} °C) – nicht in praller Sonne oder Trockenheit"
                if is_de
                else f"Heat warning ({temp_c:.1f} °C) – avoid midday sun or dry soil"
            )
    if w in {"rainy", "pouring", "lightning-rainy", "snowy"}:
        if care_type in {"scarify", "topdress_sand", "prune"}:
            return (
                "Nässehinweis – bei nassem Wetter/Boden möglichst verschieben"
                if is_de
                else "Wet weather – consider postponing until surface dries"
            )
    return ""


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    last_day = py_calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def _clamp_to_active_month(target: date, active_months: list[int]) -> date:
    """Move date forward into the first day of the next allowed active month if in season pause."""
    allowed = set(active_months or range(1, 13))
    if target.month in allowed:
        return target
    year = target.year
    month = target.month
    for _ in range(13):
        month += 1
        if month > 12:
            month = 1
            year += 1
        if month in allowed:
            return date(year, month, 1)
    return target


def _rule_history(
    history: list[HistoryEntry],
    plant_id: str,
    rule_id: str,
) -> list[HistoryEntry]:
    entries = [
        h for h in history if h.plant_id == plant_id and h.rule_id == rule_id
    ]
    entries.sort(key=lambda h: (h.performed_at, h.entry_id))
    return entries


def _make_task(
    plant: Plant,
    area_name: str,
    rule: CareRule,
    status: str,
    due_date: date,
    window_start: date,
    window_end: date,
    cycle_key: str,
    today: date,
    temp_c: float | None,
    weather_state: str | None,
    language: str,
) -> CareTask:
    hint = ""
    if status in OPEN_STATUSES:
        hint = evaluate_weather_hint(rule.care_type, temp_c, weather_state, language)
    return CareTask(
        task_id=f"{plant.plant_id}__{rule.rule_id}__{cycle_key}",
        plant_id=plant.plant_id,
        plant_name=plant.name,
        plant_type=plant.plant_type,
        area_id=plant.area_id,
        area_name=area_name,
        rule_id=rule.rule_id,
        care_type=rule.care_type,
        title=rule.title,
        status=status,
        due_date=due_date,
        window_start=window_start,
        window_end=window_end,
        cycle_key=cycle_key,
        days_until_due=(due_date - today).days,
        schedule_mode=rule.schedule_mode,
        product=rule.product,
        calculated_amount=format_dosage(plant.area_sqm, rule.dosage_per_sqm, rule.dosage_text),
        notes=rule.notes,
        weather_hint=hint,
    )


def compute_rule_tasks(
    plant: Plant,
    area_name: str,
    rule: CareRule,
    history: list[HistoryEntry],
    today: date,
    *,
    horizon_days: int = 365,
    temp_c: float | None = None,
    weather_state: str | None = None,
    language: str = "de",
) -> list[CareTask]:
    """Compute active and upcoming scheduled CareTask instances for one CareRule."""
    if not rule.enabled:
        return []

    rule_hist = _rule_history(history, plant.plant_id, rule.rule_id)
    anchor = date.fromisoformat(rule.anchor_date) if rule.anchor_date else today
    horizon_end = today + timedelta(days=horizon_days)
    tasks: list[CareTask] = []

    if rule.schedule_mode == SCHEDULE_SEASONAL:
        months = sorted(set(rule.months or [today.month]))
        repeat_years = max(1, int(rule.repeat_years or 1))
        done_cycles = {h.scheduled_for for h in rule_hist if h.scheduled_for}
        # Also mark the performed_at YYYY-MM if scheduled_for wasn't explicitly set
        for h in rule_hist:
            if not h.scheduled_for and len(h.performed_at) >= 7:
                done_cycles.add(h.performed_at[:7])

        # Determine base year for multi-year repeat_years cadence (e.g. every 2 or 3 years)
        base_year = anchor.year
        if rule_hist:
            last_hist = rule_hist[-1]
            if last_hist.scheduled_for and len(last_hist.scheduled_for) >= 4:
                base_year = int(last_hist.scheduled_for[:4])
            elif len(last_hist.performed_at) >= 4:
                base_year = int(last_hist.performed_at[:4])

        end_year = max(today.year + 2, horizon_end.year + 1)
        for year in range(today.year - 1, end_year):
            if repeat_years > 1 and (year - base_year) % repeat_years != 0:
                continue
            for month in months:
                cycle_key = f"{year:04d}-{month:02d}"
                if cycle_key in done_cycles:
                    continue
                w_start, w_end = _month_bounds(year, month)
                if w_end < anchor:
                    continue
                if w_start > horizon_end:
                    continue

                if rule.window_display == WINDOW_DISPLAY_TARGET_DAY:
                    target_day = min(rule.preferred_day, w_end.day)
                    due_d = date(year, month, target_day)
                    cal_start = due_d
                    cal_end = due_d
                else:
                    due_d = w_end
                    cal_start = w_start
                    cal_end = w_end

                lead_start = cal_start - timedelta(days=rule.lead_days)
                if due_d < today:
                    status = STATUS_OVERDUE
                elif cal_start <= today <= due_d:
                    status = STATUS_DUE
                elif lead_start <= today < cal_start:
                    status = STATUS_UPCOMING
                else:
                    status = STATUS_SCHEDULED

                tasks.append(
                    _make_task(
                        plant,
                        area_name,
                        rule,
                        status,
                        due_d,
                        cal_start,
                        cal_end,
                        cycle_key,
                        today,
                        temp_c,
                        weather_state,
                        language,
                    )
                )
        return tasks

    # SCHEDULE_INTERVAL (with active_months season pause & completion-relative next date)
    interval_days = max(1, int(rule.interval_days or 30))
    if rule_hist:
        last_performed = date.fromisoformat(rule_hist[-1].performed_at)
        raw_due = last_performed + timedelta(days=interval_days)
    else:
        raw_due = anchor

    next_due = _clamp_to_active_month(raw_due, rule.active_months)
    if next_due < today:
        first_status = STATUS_OVERDUE
    elif next_due == today:
        first_status = STATUS_DUE
    elif next_due <= today + timedelta(days=rule.lead_days):
        first_status = STATUS_UPCOMING
    else:
        first_status = STATUS_SCHEDULED

    if next_due <= horizon_end:
        tasks.append(
            _make_task(
                plant,
                area_name,
                rule,
                first_status,
                next_due,
                next_due,
                next_due,
                next_due.isoformat(),
                today,
                temp_c,
                weather_state,
                language,
            )
        )

    # Project subsequent future interval occurrences for calendar & multi-year preview
    cursor = max(next_due, today)
    max_projections = max(200, (horizon_days // interval_days) + 30)
    for _ in range(max_projections):
        projected_raw = cursor + timedelta(days=interval_days)
        projected = _clamp_to_active_month(projected_raw, rule.active_months)
        if projected <= cursor:
            projected = cursor + timedelta(days=interval_days)
        if projected > horizon_end:
            break
        tasks.append(
            _make_task(
                plant,
                area_name,
                rule,
                STATUS_SCHEDULED,
                projected,
                projected,
                projected,
                projected.isoformat(),
                today,
                temp_c,
                weather_state,
                language,
            )
        )
        cursor = projected

    return tasks


def compute_all_tasks(
    plants: list[Plant],
    areas: list[Area],
    history: list[HistoryEntry],
    today: date,
    *,
    horizon_days: int = 365,
    temp_c: float | None = None,
    weather_state: str | None = None,
    language: str = "de",
) -> list[CareTask]:
    """Compute and sort all CareTask instances across all plants."""
    area_map = {a.area_id: a.name for a in areas}
    all_tasks: list[CareTask] = []
    for plant in plants:
        area_name = area_map.get(plant.area_id, plant.area_id)
        for rule in plant.rules:
            all_tasks.extend(
                compute_rule_tasks(
                    plant,
                    area_name,
                    rule,
                    history,
                    today,
                    horizon_days=horizon_days,
                    temp_c=temp_c,
                    weather_state=weather_state,
                    language=language,
                )
            )
    status_rank = {
        STATUS_OVERDUE: 0,
        STATUS_DUE: 1,
        STATUS_UPCOMING: 2,
        STATUS_SCHEDULED: 3,
    }
    all_tasks.sort(key=lambda t: (t.due_date, status_rank.get(t.status, 9), t.plant_name.lower(), t.title.lower()))
    return all_tasks


def build_plant_month_matrix(
    plant: Plant,
    area_name: str,
    history: list[HistoryEntry],
    today: date,
    *,
    year: int | None = None,
    language: str = "de",
) -> list[dict[str, Any]]:
    """Build a 12-month care matrix (months 1..12) for one plant's detail page."""
    target_year = year or today.year
    year_end = date(target_year, 12, 31)
    needed_horizon = max(400, (year_end - today).days + 31)
    rows: list[dict[str, Any]] = []
    for rule in plant.rules:
        tasks = compute_rule_tasks(
            plant,
            area_name,
            rule,
            history,
            today,
            horizon_days=needed_horizon,
            language=language,
        )
        rule_hist = _rule_history(history, plant.plant_id, rule.rule_id)
        months_status: dict[str, str] = {}

        for m in range(1, 13):
            ym = f"{target_year:04d}-{m:02d}"
            # Check history first for this month
            hist_in_month = [
                h
                for h in rule_hist
                if (h.scheduled_for == ym or h.performed_at.startswith(ym))
            ]
            if any(h.action == ACTION_COMPLETED for h in hist_in_month):
                months_status[str(m)] = STATUS_COMPLETED
                continue
            if any(h.action == ACTION_SKIPPED for h in hist_in_month):
                months_status[str(m)] = STATUS_SKIPPED
                continue

            # Check computed tasks touching this month
            month_tasks = [
                t
                for t in tasks
                if (
                    (t.window_start.year == target_year and t.window_start.month == m)
                    or (t.due_date.year == target_year and t.due_date.month == m)
                )
            ]
            if month_tasks:
                # Pick highest priority status in that month
                prio = {STATUS_OVERDUE: 0, STATUS_DUE: 1, STATUS_UPCOMING: 2, STATUS_SCHEDULED: 3}
                month_tasks.sort(key=lambda t: prio.get(t.status, 9))
                months_status[str(m)] = month_tasks[0].status
            elif rule.schedule_mode == SCHEDULE_INTERVAL and m in rule.active_months:
                months_status[str(m)] = "active_season"
            else:
                months_status[str(m)] = "inactive"

        rows.append(
            {
                "rule_id": rule.rule_id,
                "title": rule.title,
                "care_type": rule.care_type,
                "schedule_mode": rule.schedule_mode,
                "enabled": rule.enabled,
                "product": rule.product,
                "calculated_amount": format_dosage(plant.area_sqm, rule.dosage_per_sqm, rule.dosage_text),
                "months": months_status,
            }
        )
    return rows
