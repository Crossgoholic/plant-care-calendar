"""Tests for public plant species search, conversion, and multi-year calendar events."""

from __future__ import annotations

from datetime import datetime, timedelta
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import frame
from homeassistant.util import dt as dt_util

from custom_components.plant_care_calendar.calendar import PlantCareCalendarEntity
from custom_components.plant_care_calendar.const import DOMAIN
from custom_components.plant_care_calendar.coordinator import PlantCareCoordinator
from custom_components.plant_care_calendar.public_sources import (
    _OPENPLANTDB_MEMORY,
    _openplantdb_record_to_draft,
    default_rules_for_type,
    is_plant_wikipedia_page,
    search_openplantdb,
    search_wikipedia,
)
from custom_components.plant_care_calendar.storage import PlantCareStorage
from custom_components.plant_care_calendar.websocket_api import (
    ws_import_public_plant,
    ws_preview_public_plant,
    ws_search_public_plants,
)
from tests.test_ha_integration import _FakeWSConnection, _make_entry


def test_openplantdb_record_conversion_and_defaults() -> None:
    """Verify OpenPlantDB botanical metadata maps cleanly to CareRules."""
    rec = {
        "slug": "ac-valley-sunset-strawberry",
        "common_name": "AC Valley Sunset Strawberry",
        "scientific_name": "Fragaria x ananassa",
        "category": "berry",
        "subcategory": "strawberry",
        "season": "perennial",
        "sow_method": "transplant",
        "frost_tolerance": "half-hardy",
        "planting": {"anchor": "spring", "weeks_from_anchor": {"min": -2, "max": 4}, "note": "Early spring"},
        "sun": "full",
        "water": "moderate",
        "directions": "Grow in full sun.",
    }
    draft = _openplantdb_record_to_draft(rec, language="de")
    assert draft["plant_type"] == "shrub"
    assert len(draft["rules"]) == 4  # planting, water, fertilize, winter protection
    assert any(r["care_type"] == "water" and r["interval_days"] == 7 for r in draft["rules"])
    assert any(r["care_type"] == "protect" for r in draft["rules"])

    house_rules = default_rules_for_type("houseplant", language="de")
    assert any(r["care_type"] == "repot" and r["repeat_years"] == 2 for r in house_rules)


def test_wikipedia_plant_filter_rules() -> None:
    """Verify non-plant pages (disambiguation, people, films, animals) are rejected while plants/cultivars pass."""
    ok_plant, score_plant = is_plant_wikipedia_page(
        "Echter Lavendel",
        "Der Echte Lavendel ist eine Pflanzenart aus der Familie der Lippenblütler.",
        ["Kategorie:Heilpflanze", "Kategorie:Lippenblütler"],
        has_taxobox=True,
    )
    assert ok_plant is True
    assert score_plant > 20

    ok_cultivar, _ = is_plant_wikipedia_page(
        "Rosen",
        "Rosen (Rosa) sind die namensgebenden Pflanzen der taxonomischen Gattung.",
        [],
        has_taxobox=False,
    )
    assert ok_cultivar is True

    for title, extract, cats, taxobox in [
        ("Merlin Rose", "Merlin Rose (* 1993 in Berlin) ist ein deutscher Schauspieler.", ["Kategorie:Filmschauspieler"], False),
        ("Birnenkuchen mit Lavendel", "Ein französischer Spielfilm aus dem Jahr 2015.", ["Kategorie:Filmtitel 2015"], False),
        ("Rose", "Rose steht für: ...", ["Kategorie:Begriffsklärung"], False),
        ("Rosenkäfer", "Der Goldglänzende Rosenkäfer ist eine Käferart (Insekt).", ["Kategorie:Käfer"], True),
    ]:
        ok, _ = is_plant_wikipedia_page(title, extract, cats, has_taxobox=taxobox)
        assert ok is False, f"Expected non-plant to be filtered: {title}"


async def test_wikipedia_dual_search_filters_and_unfiltered_toggle(tmp_path: Path) -> None:
    """Verify search_wikipedia applies dual query + filtering by default and skips filter when filter_plants=False."""
    hass = HomeAssistant(str(tmp_path))
    frame.async_setup(hass)
    try:
        taxobox_pages = [
            {
                "pageid": 101,
                "index": 1,
                "title": "Büschel-Rose",
                "extract": "Die Büschel-Rose (Rosa multiflora) ist eine Pflanzenart.",
                "categories": [{"title": "Kategorie:Rosen"}],
                "fullurl": "https://de.wikipedia.org/wiki/Büschel-Rose",
            },
            {
                "pageid": 102,
                "index": 2,
                "title": "Goldglänzender Rosenkäfer",
                "extract": "Der Rosenkäfer ist ein Insekt aus der Familie der Blatthornkäfer.",
                "categories": [{"title": "Kategorie:Käfer"}],
                "fullurl": "https://de.wikipedia.org/wiki/Goldglänzender_Rosenkäfer",
            },
        ]
        general_pages = [
            {
                "pageid": 201,
                "index": 1,
                "title": "Merlin Rose",
                "extract": "Merlin Rose (* 1993) ist ein deutscher Schauspieler.",
                "categories": [{"title": "Kategorie:Deutscher"}],
                "fullurl": "https://de.wikipedia.org/wiki/Merlin_Rose",
            },
            {
                "pageid": 202,
                "index": 2,
                "title": "Rosen",
                "extract": "Rosen (Rosa) sind die namensgebenden Pflanzen der Gattung.",
                "categories": [],
                "fullurl": "https://de.wikipedia.org/wiki/Rosen",
            },
        ]

        async def _fake_wiki_query(_session: object, _url: str, gsrsearch: str, _limit: int) -> list[dict]:
            return taxobox_pages if "hastemplate" in gsrsearch else general_pages

        with (
            patch(
                "custom_components.plant_care_calendar.public_sources.async_get_clientsession",
                return_value=object(),
            ),
            patch(
                "custom_components.plant_care_calendar.public_sources._wiki_query",
                side_effect=_fake_wiki_query,
            ),
        ):
            filtered = await search_wikipedia(hass, "Rose", language="de", limit=8, filter_plants=True)
            assert [h["common_name"] for h in filtered] == ["Büschel-Rose", "Rosen"]

            unfiltered = await search_wikipedia(hass, "Rose", language="de", limit=8, filter_plants=False)
            assert [h["common_name"] for h in unfiltered] == ["Merlin Rose", "Rosen"]
    finally:
        await hass.async_stop()


async def test_public_search_import_and_multiyear_calendar(tmp_path: Path) -> None:
    """Verify searching cached OpenPlantDB, importing via WS, and querying 4-year calendar events."""
    _OPENPLANTDB_MEMORY["items"] = None
    hass = HomeAssistant(str(tmp_path))
    frame.async_setup(hass)
    try:
        storage_dir = Path(hass.config.path(".storage"))
        storage_dir.mkdir(parents=True, exist_ok=True)
        (storage_dir / "plant_care_calendar_openplantdb.json").write_text(
            json.dumps(
                [
                    {
                        "slug": "roma-tomato",
                        "common_name": "Roma Tomato",
                        "scientific_name": "Solanum lycopersicum",
                        "category": "vegetable",
                        "subcategory": "tomato",
                        "season": "annual",
                        "sow_method": "transplant",
                        "frost_tolerance": "tender",
                        "planting": {"anchor": "spring", "weeks_from_anchor": {"min": 2, "max": 4}},
                        "sun": "full",
                        "water": "high",
                        "directions": "Needs warm sunny spot.",
                    }
                ]
            ),
            encoding="utf-8",
        )

        entry = _make_entry()
        storage = PlantCareStorage(hass, entry.entry_id, language="de")
        await storage.async_load()
        coord = PlantCareCoordinator(hass, entry, storage)
        hass.data[DOMAIN] = {"entries": {entry.entry_id: coord}}

        hits = await search_openplantdb(hass, "roma", limit=5)
        assert len(hits) == 1
        assert hits[0]["source_id"] == "roma-tomato"

        conn = _FakeWSConnection()
        with patch(
            "custom_components.plant_care_calendar.public_sources.search_wikipedia",
            new=AsyncMock(
                return_value=[
                    {
                        "source": "wikipedia",
                        "source_id": "de:1234",
                        "common_name": "Lavendel",
                        "scientific_name": "",
                        "category": "perennial",
                        "summary": "Beliebte Staude, Rückschnitt im März.",
                        "image_url": "",
                        "source_url": "https://de.wikipedia.org/wiki/Lavendel",
                        "details_ready": True,
                    }
                ]
            ),
        ):
            await ws_search_public_plants.__wrapped__(
                hass,
                conn,
                {"id": 1, "type": f"{DOMAIN}/search_public_plants", "query": "roma", "source": "all", "limit": 5},
            )
        search_res = conn.results[-1][1]
        assert {h["source"] for h in search_res["hits"]} == {"wikipedia", "openplantdb"}

        await ws_preview_public_plant.__wrapped__(
            hass,
            conn,
            {"id": 2, "type": f"{DOMAIN}/preview_public_plant", "source": "openplantdb", "source_id": "roma-tomato"},
        )
        assert conn.results[-1][1]["draft"]["name"] == "Roma Tomato"

        await ws_import_public_plant.__wrapped__(
            hass,
            conn,
            {
                "id": 3,
                "type": f"{DOMAIN}/import_public_plant",
                "source": "openplantdb",
                "source_id": "roma-tomato",
                "name": "Meine Roma-Tomate",
                "area_id": "hauptgarten",
            },
        )
        assert conn.results[-1][1]["plant"]["name"] == "Meine Roma-Tomate"

        # Query calendar events 4 years into the future (beyond default 3-year horizon)
        cal = PlantCareCalendarEntity(coord, entry)
        today = dt_util.now().date()
        year_4_start = datetime(today.year + 4, 1, 1)
        year_4_end = datetime(today.year + 4, 12, 31)
        events = await cal.async_get_events(hass, year_4_start, year_4_end)
        assert len(events) >= 1
        assert all(ev.start.year == today.year + 4 for ev in events)
        assert not conn.errors
    finally:
        _OPENPLANTDB_MEMORY["items"] = None
        await hass.async_stop()
