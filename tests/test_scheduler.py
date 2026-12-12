"""Unit tests for the pure-Python scheduling, dosage, and weather hint engine."""

from __future__ import annotations

from datetime import date

from custom_components.plant_care_calendar.const import (
    ACTION_COMPLETED,
    ACTION_SKIPPED,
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
from custom_components.plant_care_calendar.models import Area, CareRule, HistoryEntry, Plant
from custom_components.plant_care_calendar.scheduler import (
    build_plant_month_matrix,
    compute_all_tasks,
    compute_rule_tasks,
    evaluate_weather_hint,
    format_dosage,
)


def test_format_dosage_calculation() -> None:
    """Verify g/m² × m² formatting into grams and kilograms."""
    assert format_dosage(180.0, 35.0) == "6.3 kg (35 g/m² × 180 m²)"
    assert format_dosage(20.0, 25.0) == "500 g (25 g/m² × 20 m²)"
    assert format_dosage(None, 35.0, "1 Handvoll") == "1 Handvoll"


def test_seasonal_windows_due_overdue_and_skip() -> None:
    """Seasonal windows handle pre-anchor ignore, due in active month, overdue after end, and skip."""
    plant = Plant(
        plant_id="rasen",
        name="Hauptrasen",
        plant_type="lawn",
        area_id="garten",
        area_sqm=150.0,
        rules=[
            CareRule(
                rule_id="vert",
                care_type="scarify",
                title="Vertikutieren",
                schedule_mode=SCHEDULE_SEASONAL,
                months=[4, 9],
                anchor_date="2026-03-01",
                lead_days=7,
            )
        ],
    )

    # On 2026-04-10, April window is due and September is scheduled
    tasks_apr = compute_rule_tasks(plant, "Garten", plant.rules[0], [], date(2026, 4, 10), horizon_days=200)
    assert tasks_apr[0].cycle_key == "2026-04"
    assert tasks_apr[0].status == STATUS_DUE
    assert tasks_apr[1].cycle_key == "2026-09"
    assert tasks_apr[1].status == STATUS_SCHEDULED

    # On 2026-05-02 without history, April window became overdue
    tasks_may = compute_rule_tasks(plant, "Garten", plant.rules[0], [], date(2026, 5, 2), horizon_days=200)
    assert tasks_may[0].cycle_key == "2026-04"
    assert tasks_may[0].status == STATUS_OVERDUE

    # Skipping April moves next open task to September (upcoming on Aug 26 with 7 lead days)
    hist = [
        HistoryEntry(
            entry_id="h1",
            plant_id="rasen",
            rule_id="vert",
            action=ACTION_SKIPPED,
            scheduled_for="2026-04",
            performed_at="2026-05-03",
        )
    ]
    tasks_aug = compute_rule_tasks(plant, "Garten", plant.rules[0], hist, date(2026, 8, 26), horizon_days=200)
    assert tasks_aug[0].cycle_key == "2026-09"
    assert tasks_aug[0].status == STATUS_UPCOMING


def test_seasonal_target_day_lead_time() -> None:
    """Target-day seasonal windows honor preferred_day and lead_days."""
    plant = Plant(
        plant_id="rose",
        name="Rose",
        rules=[
            CareRule(
                rule_id="prune",
                care_type="prune",
                title="Schnitt",
                schedule_mode=SCHEDULE_SEASONAL,
                months=[3],
                preferred_day=20,
                window_display=WINDOW_DISPLAY_TARGET_DAY,
                anchor_date="2026-01-01",
                lead_days=5,
            )
        ],
    )
    tasks = compute_rule_tasks(plant, "Beet", plant.rules[0], [], date(2026, 3, 16), horizon_days=90)
    assert tasks[0].due_date == date(2026, 3, 20)
    assert tasks[0].status == STATUS_UPCOMING


def test_interval_completion_relative_and_season_pause() -> None:
    """Interval recalculates from performed_at and jumps across winter pause into March."""
    plant = Plant(
        plant_id="rasen",
        name="Rasen",
        area_sqm=200.0,
        rules=[
            CareRule(
                rule_id="fert",
                care_type="fertilize",
                title="Düngen",
                schedule_mode=SCHEDULE_INTERVAL,
                interval_days=42,
                active_months=[3, 4, 5, 6, 7, 8, 9, 10],
                anchor_date="2026-04-01",
                lead_days=7,
                dosage_per_sqm=35.0,
            )
        ],
    )
    # Completed on 2026-10-15 -> +42 days = 2026-11-26 -> season pause Nov-Feb -> clamped to 2027-03-01
    hist = [
        HistoryEntry(
            entry_id="h_oct",
            plant_id="rasen",
            rule_id="fert",
            action=ACTION_COMPLETED,
            performed_at="2026-10-15",
        )
    ]
    tasks = compute_rule_tasks(plant, "Garten", plant.rules[0], hist, date(2026, 10, 20), horizon_days=200)
    assert tasks[0].due_date == date(2027, 3, 1)
    assert tasks[0].status == STATUS_SCHEDULED
    assert tasks[0].calculated_amount == "7 kg (35 g/m² × 200 m²)"


def test_weather_hints() -> None:
    """Advisory hints trigger on frost, heat, and rain."""
    assert "Frostgefahr" in evaluate_weather_hint("fertilize", 0.5, "cloudy", "de")
    assert "Hitzehinweis" in evaluate_weather_hint("prune", 31.0, "sunny", "de")
    assert "Nässehinweis" in evaluate_weather_hint("scarify", 15.0, "rainy", "de")
    assert evaluate_weather_hint("fertilize", 16.0, "sunny", "de") == ""


def test_month_matrix_and_sorting() -> None:
    """Verify 12-month matrix status mapping and global task sorting."""
    areas = [Area(area_id="g", name="Garten")]
    plant = Plant(
        plant_id="rasen",
        name="Rasen",
        area_id="g",
        rules=[
            CareRule(
                rule_id="vert",
                care_type="scarify",
                title="Vertikutieren",
                schedule_mode=SCHEDULE_SEASONAL,
                months=[4, 9],
                anchor_date="2026-01-01",
            ),
            CareRule(
                rule_id="lime",
                care_type="lime",
                title="Kalken",
                schedule_mode=SCHEDULE_SEASONAL,
                months=[11],
                anchor_date="2026-01-01",
            ),
        ],
    )
    hist = [
        HistoryEntry(
            entry_id="h1",
            plant_id="rasen",
            rule_id="vert",
            action=ACTION_COMPLETED,
            scheduled_for="2026-04",
            performed_at="2026-04-12",
        )
    ]
    all_t = compute_all_tasks([plant], areas, hist, date(2026, 9, 5), horizon_days=180)
    assert all_t[0].rule_id == "vert"
    assert all_t[0].status == STATUS_DUE

    matrix = build_plant_month_matrix(plant, "Garten", hist, date(2026, 9, 5), year=2026)
    assert matrix[0]["months"]["4"] == STATUS_COMPLETED
    assert matrix[0]["months"]["9"] == STATUS_DUE
    assert matrix[1]["months"]["11"] == STATUS_SCHEDULED
    assert matrix[1]["months"]["1"] == "inactive"


def test_multi_year_horizon_and_repeat_years() -> None:
    """Seasonal and interval rules project across multiple years and honor repeat_years."""
    plant = Plant(
        plant_id="multi",
        name="Orchidee",
        rules=[
            CareRule(
                rule_id="repot",
                care_type="repot",
                title="Umtopfen",
                schedule_mode=SCHEDULE_SEASONAL,
                months=[3],
                repeat_years=2,
                anchor_date="2026-01-01",
            ),
            CareRule(
                rule_id="fert",
                care_type="fertilize",
                title="Düngen",
                schedule_mode=SCHEDULE_INTERVAL,
                interval_days=60,
                active_months=[4, 6, 8],
                anchor_date="2026-04-01",
            ),
        ],
    )
    tasks_repot = compute_rule_tasks(plant, "Innen", plant.rules[0], [], date(2026, 2, 1), horizon_days=1500)
    repot_years = [t.due_date.year for t in tasks_repot]
    assert repot_years == [2026, 2028, 2030]

    tasks_fert = compute_rule_tasks(plant, "Innen", plant.rules[1], [], date(2026, 2, 1), horizon_days=1100)
    fert_years = {t.due_date.year for t in tasks_fert}
    assert {2026, 2027, 2028}.issubset(fert_years)

    matrix_2028 = build_plant_month_matrix(plant, "Innen", [], date(2026, 2, 1), year=2028)
    assert matrix_2028[0]["months"]["3"] == STATUS_SCHEDULED
    matrix_2027 = build_plant_month_matrix(plant, "Innen", [], date(2026, 2, 1), year=2027)
    assert matrix_2027[0]["months"]["3"] == "inactive"
