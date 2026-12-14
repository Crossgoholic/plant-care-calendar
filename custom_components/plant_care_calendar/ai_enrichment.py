"""OpenRouter AI enrichment generating species-specific CareRules."""

from __future__ import annotations

from datetime import date
import json
import re
from typing import Any
from uuid import uuid4

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CARE_TYPES,
    DEFAULT_CLIMATE_REGION,
    DEFAULT_OPENROUTER_MODEL,
    PLANT_TYPES,
    SCHEDULE_INTERVAL,
    SCHEDULE_MODES,
    SCHEDULE_SEASONAL,
)
from .models import CareRule

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
APP_REFERER = "https://github.com/Crossgoholic/plant-care-calendar"
APP_TITLE = "Plant Care Calendar (Home Assistant)"


def _strip_json_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    # Fallback: extract outermost JSON object if model added preamble/postscript
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _sanitize_ai_payload(
    raw: dict[str, Any] | list[Any],
    *,
    fallback_plant_type: str,
    default_lead_days: int = 7,
) -> dict[str, Any]:
    """Validate and normalize OpenRouter JSON output into safe CareRule dicts."""
    if isinstance(raw, list):
        raw = {"rules": raw}
    if not isinstance(raw, dict):
        raise ValueError("OpenRouter returned invalid JSON structure")

    ptype = str(raw.get("plant_type") or fallback_plant_type).strip().lower()
    if ptype not in PLANT_TYPES:
        ptype = fallback_plant_type if fallback_plant_type in PLANT_TYPES else "custom"

    raw_notes = raw.get("notes") or ""
    if isinstance(raw_notes, dict):
        notes = " | ".join(f"{k}: {v}" for k, v in raw_notes.items() if v)
    elif isinstance(raw_notes, list):
        notes = " ".join(str(x) for x in raw_notes if x)
    else:
        notes = str(raw_notes).strip()
    today_iso = date.today().isoformat()
    rules_out: list[dict[str, Any]] = []

    for idx, item in enumerate(raw.get("rules") or [], start=1):
        if not isinstance(item, dict) or not item.get("title"):
            continue
        care_type = str(item.get("care_type") or "custom").strip().lower()
        if care_type not in CARE_TYPES:
            care_type = "custom"

        mode = str(item.get("schedule_mode") or SCHEDULE_SEASONAL).strip().lower()
        if mode not in SCHEDULE_MODES:
            mode = SCHEDULE_SEASONAL

        months = [int(m) for m in (item.get("months") or []) if str(m).isdigit() and 1 <= int(m) <= 12]
        active = [int(m) for m in (item.get("active_months") or []) if str(m).isdigit() and 1 <= int(m) <= 12]
        interval_days = item.get("interval_days")

        if mode == SCHEDULE_SEASONAL and not months:
            months = [4]
        if mode == SCHEDULE_INTERVAL:
            interval_days = max(1, int(interval_days or 14))
            if not active:
                active = list(range(1, 13))

        rule = CareRule.from_dict(
            {
                "rule_id": f"ai_{uuid4().hex[:8]}_{idx}",
                "care_type": care_type,
                "title": str(item["title"]).strip()[:120],
                "schedule_mode": mode,
                "months": months,
                "preferred_day": item.get("preferred_day") or 15,
                "window_display": "span",
                "repeat_years": item.get("repeat_years") or 1,
                "interval_days": interval_days,
                "active_months": active or list(range(1, 13)),
                "anchor_date": today_iso,
                "lead_days": item.get("lead_days") if item.get("lead_days") is not None else default_lead_days,
                "product": str(item.get("product") or "").strip(),
                "dosage_per_sqm": item.get("dosage_per_sqm"),
                "dosage_text": str(item.get("dosage_text") or "").strip(),
                "notes": str(item.get("notes") or "").strip(),
                "enabled": True,
            }
        )
        rules_out.append(rule.to_dict())

    if not rules_out:
        raise ValueError("OpenRouter returned no valid care rules")

    return {
        "plant_type": ptype,
        "notes": notes,
        "rules": rules_out,
    }


def merge_enriched_rules(
    existing_rules: list[dict[str, Any]],
    new_rules: list[dict[str, Any]],
    *,
    mode: str = "replace",
) -> list[dict[str, Any]]:
    """Replace existing rules or merge only missing care rules without duplicating."""
    if mode != "merge":
        return list(new_rules)

    merged = list(existing_rules)
    existing_keys = {
        (str(r.get("care_type") or ""), str(r.get("title") or "").strip().lower())
        for r in existing_rules
    }
    existing_types = {str(r.get("care_type") or "") for r in existing_rules}
    for rule in new_rules:
        key = (str(rule.get("care_type") or ""), str(rule.get("title") or "").strip().lower())
        if key in existing_keys:
            continue
        # Avoid adding generic duplicate of same care_type if exact match or close overlap
        if rule.get("care_type") in existing_types and rule.get("care_type") in ("water", "scarify", "lime", "topdress_sand"):
            continue
        merged.append(rule)
        existing_keys.add(key)
        existing_types.add(str(rule.get("care_type") or ""))
    return merged


async def enrich_plant_with_openrouter(
    hass: HomeAssistant,
    *,
    api_key: str,
    model: str = DEFAULT_OPENROUTER_MODEL,
    climate_region: str = DEFAULT_CLIMATE_REGION,
    language: str = "de",
    plant_name: str,
    plant_type: str = "custom",
    area_name: str = "",
    area_sqm: float | None = None,
    existing_notes: str = "",
    default_lead_days: int = 7,
) -> dict[str, Any]:
    """Call OpenRouter to generate species-specific CareRules and care profile notes."""
    if not api_key:
        raise ValueError("OpenRouter API key is not configured")
    if not plant_name.strip():
        raise ValueError("Plant name must not be empty")

    is_de = language.lower().startswith("de")
    lang_label = "Deutsch" if is_de else "English"

    system_prompt = (
        "Du bist ein erfahrener Gärtnermeister und Botaniker. "
        f"Erstelle für die Klimaregion '{climate_region}' einen präzisen, artspezifischen Pflegeplan in Sprache '{lang_label}'. "
        "Vermeide generische Standardmonate: berücksichtige artspezifische Besonderheiten "
        "(z. B. Steinobst nach der Ernte im Sommer schneiden; Bauernhortensie am alten Holz nur ausputzen vs. "
        "Rispenhortensie kräftiger Frühjahrsschnitt; mediterrane Kräuter; Zimmerpflanzen mit Winterpause beim Düngen; "
        "Rasen mit Düngen, Vertikutieren, Sanden, Kalken; mehrjährige Maßnahmen wie Umtopfen alle 2 Jahre mit repeat_years=2). "
        "Antworte AUSSCHLIESSLICH mit einem gültigen JSON-Objekt ohne Markdown-Erklärungstext."
    )

    user_payload = {
        "plant_name": plant_name.strip(),
        "current_plant_type": plant_type,
        "location_area": area_name,
        "area_sqm": area_sqm,
        "context_notes": existing_notes[:1200],
        "climate_region": climate_region,
        "required_json_schema": {
            "plant_type": list(PLANT_TYPES),
            "notes": "Kurzer Steckbrief: Standort/Licht, Boden/pH, Gießverhalten, Winterhärte (max 450 Zeichen)",
            "rules": [
                {
                    "care_type": list(CARE_TYPES),
                    "title": "Präziser Maßnahmentitel",
                    "schedule_mode": ["seasonal_windows", "interval"],
                    "months": "Liste 1..12 (bei seasonal_windows, sonst [])",
                    "repeat_years": "Ganzzahl >= 1 (z. B. 2 für alle 2 Jahre)",
                    "interval_days": "Ganzzahl oder null (nur bei interval)",
                    "active_months": "Liste erlaubter Monate 1..12 (bei interval, sonst 1..12)",
                    "lead_days": "Empfohlene Vorlaufzeit in Tagen (1..14)",
                    "product": "Empfohlenes Produkt / Düngertyp / Werkzeug",
                    "dosage_per_sqm": "Zahl in g/m² (falls flächenbezogen sinnvoll, sonst null)",
                    "dosage_text": "Alternative Mengenangabe (falls dosage_per_sqm null)",
                    "notes": "Konkreter Praxistipp für diese Art und Maßnahme",
                }
            ],
        },
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": APP_REFERER,
        "X-Title": APP_TITLE,
    }
    body: dict[str, Any] = {
        "model": model or DEFAULT_OPENROUTER_MODEL,
        "temperature": 0.2,
        "max_tokens": 2500,
        "reasoning": {"effort": "none"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
        "response_format": {"type": "json_object"},
    }

    session = async_get_clientsession(hass)

    async def _post(req_body: dict[str, Any]) -> dict[str, Any]:
        try:
            async with session.post(
                OPENROUTER_URL,
                headers=headers,
                json=req_body,
                timeout=aiohttp.ClientTimeout(total=90),
            ) as resp:
                text = await resp.text()
                if resp.status in (400, 422):
                    if "response_format" in req_body:
                        retry_body = {k: v for k, v in req_body.items() if k != "response_format"}
                        return await _post(retry_body)
                    if "reasoning" in req_body:
                        retry_body = {k: v for k, v in req_body.items() if k != "reasoning"}
                        return await _post(retry_body)
                if resp.status != 200:
                    raise RuntimeError(f"OpenRouter HTTP {resp.status}: {text[:300]}")
                return json.loads(text)
        except TimeoutError as err:
            raise RuntimeError(
                f"OpenRouter Zeitüberschreitung nach 90 s (Modell '{model or DEFAULT_OPENROUTER_MODEL}' antwortet zu langsam)"
            ) from err

    resp_json = await _post(body)
    if resp_json.get("error"):
        err_obj = resp_json["error"]
        err_msg = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
        raise RuntimeError(f"OpenRouter Fehler: {err_msg}")
    choices = resp_json.get("choices") or []
    if not choices:
        raise RuntimeError("OpenRouter returned empty choices")
    msg_obj = choices[0].get("message") or {}
    content = str(msg_obj.get("content") or "").strip()
    if not content and msg_obj.get("reasoning"):
        content = str(msg_obj.get("reasoning") or "").strip()
    if not content:
        raise RuntimeError("OpenRouter returned empty message content")
    parsed = json.loads(_strip_json_fences(content))
    sanitized = _sanitize_ai_payload(
        parsed,
        fallback_plant_type=plant_type,
        default_lead_days=default_lead_days,
    )
    sanitized["model_used"] = resp_json.get("model") or model
    return sanitized
