"""Tests for OpenRouter AI enrichment, rule merging, template matching, and Wikipedia care parsing."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import frame

from custom_components.plant_care_calendar.ai_enrichment import (
    _sanitize_ai_payload,
    _strip_json_fences,
    enrich_plant_with_openrouter,
    merge_enriched_rules,
)
from custom_components.plant_care_calendar.const import (
    CONF_CLIMATE_REGION,
    CONF_DEFAULT_LEAD_DAYS,
    CONF_LANGUAGE,
    CONF_OPENROUTER_API_KEY,
    CONF_OPENROUTER_MODEL,
    CONF_PER_PLANT_DEVICES,
    CONF_TITLE,
    DOMAIN,
)
from custom_components.plant_care_calendar.coordinator import PlantCareCoordinator
from custom_components.plant_care_calendar.public_sources import (
    _extract_wikipedia_care_rules,
    match_builtin_template_rules,
)
from custom_components.plant_care_calendar.storage import PlantCareStorage
from custom_components.plant_care_calendar.websocket_api import ws_enrich_plant_rules
from tests.test_ha_integration import _FakeWSConnection, _make_entry


def test_wikipedia_care_extraction_and_template_matching() -> None:
    """Different species produce distinct care rules instead of identical generic rules."""
    # Curated match: Süßkirsche -> cherry summer pruning [7, 8, 9]
    matched = match_builtin_template_rules("Süßkirsche (Prunus avium)", language="de")
    assert matched is not None
    ptype, rules = matched
    assert ptype == "tree"
    prune_rule = next(r for r in rules if r["care_type"] == "prune")
    assert prune_rule["months"] == [7, 8, 9]

    # Full-article Wikipedia sentence extraction for an unmatched plant
    article = (
        "Die Feige (Ficus carica) ist ein sommergrüner Strauch. "
        "Ein leichter Rückschnitt erfolgt im Februar oder März vor dem Austrieb. "
        "Gedüngt wird im Mai mit organischem Obstbaumdünger. "
        "Junge Pflanzen benötigen im November einen Winterschutz aus Laub."
    )
    det_type, wiki_rules = _extract_wikipedia_care_rules("Echte Feige", article, "shrub", language="de")
    assert det_type == "shrub"
    by_care = {r["care_type"]: r for r in wiki_rules}
    assert by_care["prune"]["months"] == [2, 3]
    assert by_care["fertilize"]["months"] == [5]
    assert by_care["protect"]["months"] == [11]


def test_strip_fences_sanitize_and_merge() -> None:
    """Validate OpenRouter JSON parsing, sanitization, and duplicate-free merging."""
    fenced = '```json\n{"plant_type": "shrub", "notes": "Sonnig", "rules": [{"care_type": "prune", "title": "Sommerschnitt", "schedule_mode": "seasonal_windows", "months": [7, 8]}]}\n```'
    parsed = json.loads(_strip_json_fences(fenced))
    sanitized = _sanitize_ai_payload(parsed, fallback_plant_type="custom", default_lead_days=7)
    assert sanitized["plant_type"] == "shrub"
    assert sanitized["rules"][0]["months"] == [7, 8]

    # Top-level list & dict notes resilience
    list_sanitized = _sanitize_ai_payload(
        [{"care_type": "water", "title": "Gießen", "schedule_mode": "interval", "interval_days": 5}],
        fallback_plant_type="houseplant",
    )
    assert list_sanitized["plant_type"] == "houseplant"
    assert list_sanitized["rules"][0]["interval_days"] == 5

    dict_notes = _sanitize_ai_payload(
        {"notes": {"standort": "sonnig", "boden": "durchlässig"}, "rules": [{"care_type": "prune", "title": "Schnitt", "months": [3]}]},
        fallback_plant_type="shrub",
    )
    assert "standort: sonnig" in dict_notes["notes"]

    existing = [
        {"care_type": "water", "title": "Gießen"},
        {"care_type": "prune", "title": "Winterschnitt"},
    ]
    new_rules = [
        {"care_type": "water", "title": "Wässern"},
        {"care_type": "fertilize", "title": "Frühjahrsdüngung"},
    ]
    merged = merge_enriched_rules(existing, new_rules, mode="merge")
    assert [r["title"] for r in merged] == ["Gießen", "Winterschnitt", "Frühjahrsdüngung"]


class _MockResponse:
    def __init__(self, status: int, payload: dict) -> None:
        self.status = status
        self._payload = payload

    async def text(self) -> str:
        return json.dumps(self._payload)

    async def __aenter__(self) -> _MockResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


async def test_openrouter_enrichment_and_ws_handler(tmp_path: Path) -> None:
    """Verify OpenRouter call (including 400 response_format fallback) and ws_enrich_plant_rules."""
    hass = HomeAssistant(str(tmp_path))
    frame.async_setup(hass)
    try:
        ai_json = {
            "plant_type": "tree",
            "notes": "Sonniger, windgeschützter Standort; kalkverträglich.",
            "rules": [
                {
                    "care_type": "prune",
                    "title": "Auslichtungsschnitt Olive",
                    "schedule_mode": "seasonal_windows",
                    "months": [3, 4],
                    "repeat_years": 1,
                    "product": "Bypass-Astschere",
                    "notes": "Ins Innere wachsende Triebe entfernen.",
                },
                {
                    "care_type": "repot",
                    "title": "Kübel umtopfen",
                    "schedule_mode": "seasonal_windows",
                    "months": [4],
                    "repeat_years": 2,
                    "product": "Mediterrane Kübelpflanzenerde",
                },
            ],
        }

        call_count = 0

        def _fake_post(*_args: object, **kwargs: object) -> _MockResponse:
            nonlocal call_count
            call_count += 1
            req_json = kwargs.get("json") or {}
            # First call simulates a :free model rejecting response_format=json_object
            if call_count == 1 and "response_format" in req_json:
                return _MockResponse(400, {"error": "response_format unsupported"})
            return _MockResponse(
                200,
                {
                    "model": "google/gemini-2.5-flash",
                    "choices": [{"message": {"content": json.dumps(ai_json)}}],
                },
            )

        fake_session = MagicMock()
        fake_session.post = _fake_post

        with patch(
            "custom_components.plant_care_calendar.ai_enrichment.async_get_clientsession",
            return_value=fake_session,
        ):
            res = await enrich_plant_with_openrouter(
                hass,
                api_key="sk-or-test",
                model="google/gemini-2.5-flash",
                climate_region="Mitteleuropa (DACH)",
                plant_name="Olivenbaum",
            )
        assert call_count == 2
        assert res["plant_type"] == "tree"
        assert len(res["rules"]) == 2
        assert res["rules"][1]["repeat_years"] == 2

        # Exercise WebSocket handler
        entry = _make_entry(
            data={
                CONF_TITLE: "Pflanzenpflege",
                CONF_LANGUAGE: "de",
                CONF_PER_PLANT_DEVICES: True,
                CONF_DEFAULT_LEAD_DAYS: 7,
                CONF_OPENROUTER_API_KEY: "sk-or-test",
                CONF_OPENROUTER_MODEL: "google/gemini-2.5-flash",
                CONF_CLIMATE_REGION: "Mitteleuropa (DACH)",
            }
        )
        storage = PlantCareStorage(hass, entry.entry_id, language="de")
        await storage.async_load()
        coord = PlantCareCoordinator(hass, entry, storage)
        hass.data[DOMAIN] = {"entries": {entry.entry_id: coord}}

        conn = _FakeWSConnection()
        with patch(
            "custom_components.plant_care_calendar.ai_enrichment.async_get_clientsession",
            return_value=fake_session,
        ):
            await ws_enrich_plant_rules.__wrapped__(
                hass,
                conn,
                {
                    "id": 1,
                    "type": f"{DOMAIN}/enrich_plant_rules",
                    "name": "Olivenbaum",
                    "plant_type": "custom",
                    "area_id": "terrasse",
                    "existing_rules": [{"care_type": "water", "title": "Gießen"}],
                    "mode": "merge",
                },
            )
        assert not conn.errors
        ws_res = conn.results[-1][1]
        assert ws_res["plant_type"] == "tree"
        assert [r["care_type"] for r in ws_res["rules"]] == ["water", "prune", "repot"]
    finally:
        await hass.async_stop()
