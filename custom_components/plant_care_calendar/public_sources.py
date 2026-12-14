"""Search and import plant species from public open botanical & gardening sources."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
import json
import logging
from pathlib import Path
import re
import time
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import SCHEDULE_INTERVAL, SCHEDULE_SEASONAL
from .templates_loader import load_builtin_templates

_LOGGER = logging.getLogger(__name__)

OPENPLANTDB_URL = "https://raw.githubusercontent.com/cwfrazier1/openplantdb/main/data/plants.json"
OPENPLANTDB_CACHE_MAX_AGE_S = 30 * 24 * 3600
USER_AGENT = "PlantCareCalendar-HomeAssistant/0.1 (+https://github.com/Crossgoholic/plant-care-calendar)"

MONTH_NAME_MAP: dict[str, int] = {
    "january": 1, "januar": 1, "jan": 1,
    "february": 2, "februar": 2, "feb": 2,
    "march": 3, "märz": 3, "maerz": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5, "mai": 5,
    "june": 6, "juni": 6, "jun": 6,
    "july": 7, "juli": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oktober": 10, "oct": 10, "okt": 10,
    "november": 11, "nov": 11,
    "december": 12, "dezember": 12, "dec": 12, "dez": 12,
}

# In-process caches so repeated searches are instant
_OPENPLANTDB_MEMORY: dict[str, Any] = {"items": None, "loaded_at": 0.0}
_OPENPLANTDB_LOCK = asyncio.Lock()
_OPB_TOKEN_CACHE: dict[str, Any] = {"token": "", "expires_at": 0.0, "client_id": ""}


def _make_rule(
    care_type: str,
    title: str,
    *,
    schedule_mode: str = SCHEDULE_SEASONAL,
    months: list[int] | None = None,
    interval_days: int | None = None,
    active_months: list[int] | None = None,
    repeat_years: int = 1,
    lead_days: int = 7,
    product: str = "",
    notes: str = "",
) -> dict[str, Any]:
    return {
        "rule_id": f"pub_{uuid4().hex[:8]}",
        "care_type": care_type,
        "title": title,
        "schedule_mode": schedule_mode,
        "months": months or [],
        "preferred_day": 15,
        "window_display": "span",
        "repeat_years": repeat_years,
        "interval_days": interval_days,
        "active_months": active_months or list(range(1, 13)),
        "anchor_date": date.today().isoformat(),
        "lead_days": lead_days,
        "product": product,
        "dosage_per_sqm": None,
        "dosage_text": "",
        "notes": notes,
        "enabled": True,
    }


def _detect_plant_type_from_text(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("rasen", "lawn", "turf", "grasnarbe")):
        return "lawn"
    if any(k in low for k in ("hecke", "hedge", "liguster", "kirschlorbeer", "lebensbaum", "thuja")):
        return "hedge"
    if any(k in low for k in ("zimmerpflanze", "houseplant", "topfpflanze", "monstera", "orchidee", "ficus", "philodendron")):
        return "houseplant"
    if any(k in low for k in ("baum", "apfel", "birne", "kirsche", "pflaume", "tree", "malus", "prunus")):
        return "tree"
    if any(k in low for k in ("rose", "strauch", "hortensie", "rhododendron", "shrub", "bush", "beere", "himbeere", "johannisbeere")):
        return "shrub"
    if any(k in low for k in ("gemüse", "tomate", "gurke", "paprika", "karotte", "salat", "vegetable", "kohl", "zucchini")):
        return "vegetable"
    if any(k in low for k in ("staude", "kraut", "kräuter", "lavendel", "herb", "perennial", "blume", "flower")):
        return "perennial"
    return "custom"


def _extract_months_from_text(text: str) -> list[int]:
    low = text.lower()
    found: set[int] = set()
    for word, m in MONTH_NAME_MAP.items():
        if re.search(rf"\b{re.escape(word)}\b", low):
            found.add(m)
    return sorted(found)


def default_rules_for_type(plant_type: str, summary: str = "", language: str = "de") -> list[dict[str, Any]]:
    """Build sensible starter CareRules for a detected plant_type and description."""
    is_de = language.lower().startswith("de")
    mentioned_months = _extract_months_from_text(summary)

    if plant_type == "lawn":
        return [
            _make_rule("fertilize", "Frühjahrsdüngung" if is_de else "Spring Fertilizing", months=[3, 4]),
            _make_rule("scarify", "Vertikutieren" if is_de else "Scarifying", months=[4, 9]),
            _make_rule("topdress_sand", "Sanden" if is_de else "Topdressing", months=[4]),
            _make_rule("lime", "Kalken" if is_de else "Liming", months=[11]),
        ]
    if plant_type == "hedge":
        return [
            _make_rule("fertilize", "Frühjahrsdüngung" if is_de else "Spring Fertilizing", months=[4]),
            _make_rule("prune", "Formschnitt" if is_de else "Trimming", months=[6, 9]),
        ]
    if plant_type == "tree":
        prune_months = mentioned_months or [2, 3]
        return [
            _make_rule("prune", "Erhaltungs- / Rückschnitt" if is_de else "Pruning", months=prune_months[:3]),
            _make_rule("fertilize", "Baumscheibe düngen" if is_de else "Fertilizing", months=[3, 4]),
        ]
    if plant_type == "houseplant":
        return [
            _make_rule(
                "water",
                "Gießen & Substrat prüfen" if is_de else "Watering",
                schedule_mode=SCHEDULE_INTERVAL,
                interval_days=7,
                active_months=list(range(1, 13)),
                lead_days=1,
            ),
            _make_rule(
                "fertilize",
                "Flüssigdüngen" if is_de else "Liquid Fertilizing",
                schedule_mode=SCHEDULE_INTERVAL,
                interval_days=14,
                active_months=[3, 4, 5, 6, 7, 8, 9],
                lead_days=3,
            ),
            _make_rule(
                "repot",
                "Umtopfen prüfen" if is_de else "Check Repotting",
                months=[3, 4],
                repeat_years=2,
            ),
        ]
    if plant_type == "vegetable":
        return [
            _make_rule(
                "water",
                "Regelmäßig gießen" if is_de else "Watering",
                schedule_mode=SCHEDULE_INTERVAL,
                interval_days=4,
                active_months=[5, 6, 7, 8, 9],
                lead_days=1,
            ),
            _make_rule(
                "fertilize",
                "Nährstoffgabe / Düngen" if is_de else "Fertilizing",
                schedule_mode=SCHEDULE_INTERVAL,
                interval_days=14,
                active_months=[5, 6, 7, 8],
                lead_days=3,
            ),
        ]
    # shrub / perennial / custom
    prune_months = [m for m in mentioned_months if m in (2, 3, 4, 7, 8, 9, 10)] or [3, 4]
    return [
        _make_rule("prune", "Rückschnitt" if is_de else "Pruning", months=prune_months[:3]),
        _make_rule("fertilize", "Düngen" if is_de else "Fertilizing", months=[4, 6]),
    ]


_TEMPLATE_MATCH_KEYWORDS: dict[str, tuple[str, ...]] = {
    "lawn_shade": ("schattenrasen", "shade lawn"),
    "lawn_ornamental": ("zierrasen", "ornamental lawn"),
    "lawn_sport": ("rasen", "gebrauchsrasen", "spielrasen", "sportrasen", "lawn"),
    "rose_shrub": ("rose", "rosen", "kletterrose", "strauchrose", "beetrose"),
    "hydrangea_paniculata": ("rispenhortensie", "hydrangea paniculata"),
    "hydrangea_macrophylla": ("hortensie", "bauernhortensie", "hydrangea"),
    "lavender": ("lavendel", "lavandula", "lavender"),
    "hedge_laurel": ("kirschlorbeer", "prunus laurocerasus", "lorbeerkirsche"),
    "hedge_deciduous": ("liguster", "hainbuche", "buchenhecke", "hecke", "privet", "hornbeam"),
    "fruit_cherry_plum": ("kirsch", "süßkirsche", "sauerkirsche", "pflaume", "zwetschge", "mirabelle", "aprikose", "pfirsich", "cherry", "plum"),
    "fruit_apple_pear": ("apfel", "birne", "quitte", "apple", "pear", "malus"),
    "berry_raspberry_summer": ("himbeere", "brombeere", "raspberry", "blackberry"),
    "berry_currant": ("johannisbeere", "stachelbeere", "currant", "gooseberry"),
    "rhododendron": ("rhododendron", "azalee", "azalea"),
    "veggie_tomato": ("tomate", "tomato", "solanum lycopersicum"),
    "herbs_mediterranean": ("rosmarin", "thymian", "salbei", "oregano", "rosemary", "thyme", "sage"),
    "houseplant_orchid": ("orchidee", "phalaenopsis", "orchid"),
    "houseplant_tropical": ("monstera", "ficus", "philodendron", "zimmerpflanze", "fensterblatt", "grünlilie"),
}


def match_builtin_template_rules(title: str, *, language: str = "de") -> tuple[str, list[dict[str, Any]]] | None:
    """Match a plant name/title against curated DACH templates and return (plant_type, fresh_rules)."""
    low = title.lower()
    templates = {t.template_id: t for t in load_builtin_templates(language)}
    today_iso = date.today().isoformat()
    for tpl_id, keywords in _TEMPLATE_MATCH_KEYWORDS.items():
        if any(kw in low for kw in keywords):
            tpl = templates.get(tpl_id)
            if tpl:
                rules = []
                for idx, r in enumerate(tpl.rules, start=1):
                    d = r.to_dict()
                    d["rule_id"] = f"tpl_{uuid4().hex[:8]}_{idx}"
                    d["anchor_date"] = today_iso
                    rules.append(d)
                return tpl.plant_type, rules
    return None


def _extract_wikipedia_care_rules(
    title: str,
    full_text: str,
    detected_type: str,
    *,
    language: str = "de",
) -> tuple[str, list[dict[str, Any]]]:
    """Derive species-specific rules from curated template match and/or Wikipedia care sentences."""
    is_de = language.lower().startswith("de")

    matched = match_builtin_template_rules(title, language=language)
    if matched:
        return matched

    # Split full Wikipedia plain text into sentences and inspect care-related ones
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", full_text) if len(s.strip()) > 15]
    care_buckets: dict[str, tuple[list[int], list[str]]] = {
        "prune": ([], []),
        "fertilize": ([], []),
        "water": ([], []),
        "protect": ([], []),
        "repot": ([], []),
    }

    for sent in sentences:
        low = sent.lower()
        sent_months = _extract_months_from_text(sent)
        if any(k in low for k in ("schnitt", "zurückschneid", "schneid", "auslicht", "einkürz", "prune", "pruning")):
            care_buckets["prune"][0].extend(sent_months)
            if len(care_buckets["prune"][1]) < 2:
                care_buckets["prune"][1].append(sent[:220])
        if any(k in low for k in ("düng", "kompost", "nährstoff", "fertiliz")):
            care_buckets["fertilize"][0].extend(sent_months)
            if len(care_buckets["fertilize"][1]) < 2:
                care_buckets["fertilize"][1].append(sent[:220])
        if any(k in low for k in ("gieß", "bewässer", "wasserbedarf", "staunässe", "trockenheit", "water")):
            care_buckets["water"][0].extend(sent_months)
            if len(care_buckets["water"][1]) < 2:
                care_buckets["water"][1].append(sent[:220])
        if any(k in low for k in ("winterschutz", "frost", "überwinter", "kälteempfindlich", "winter")):
            care_buckets["protect"][0].extend(sent_months)
            if len(care_buckets["protect"][1]) < 2:
                care_buckets["protect"][1].append(sent[:220])
        if any(k in low for k in ("umtopf", "repot")):
            care_buckets["repot"][0].extend(sent_months)
            if len(care_buckets["repot"][1]) < 2:
                care_buckets["repot"][1].append(sent[:220])

    extracted_rules: list[dict[str, Any]] = []
    if care_buckets["prune"][0] or care_buckets["prune"][1]:
        months = sorted(set(care_buckets["prune"][0]))[:4] or [3, 4]
        extracted_rules.append(
            _make_rule(
                "prune",
                "Rückschnitt" if is_de else "Pruning",
                months=months,
                notes=" ".join(care_buckets["prune"][1]),
            )
        )
    if care_buckets["fertilize"][0] or care_buckets["fertilize"][1]:
        months = sorted(set(care_buckets["fertilize"][0]))[:4] or [4, 6]
        extracted_rules.append(
            _make_rule(
                "fertilize",
                "Düngen" if is_de else "Fertilizing",
                months=months,
                notes=" ".join(care_buckets["fertilize"][1]),
            )
        )
    if care_buckets["water"][1]:
        low_w = " ".join(care_buckets["water"][1]).lower()
        w_days = 14 if any(k in low_w for k in ("wenig", "trocken", "sparsam", "low")) else 5 if "viel" in low_w else 7
        extracted_rules.append(
            _make_rule(
                "water",
                "Gießen" if is_de else "Watering",
                schedule_mode=SCHEDULE_INTERVAL,
                interval_days=w_days,
                active_months=list(range(1, 13)) if detected_type == "houseplant" else [4, 5, 6, 7, 8, 9],
                lead_days=1,
                notes=" ".join(care_buckets["water"][1]),
            )
        )
    if care_buckets["protect"][1]:
        months = sorted(set(care_buckets["protect"][0]))[:3] or [10, 11]
        extracted_rules.append(
            _make_rule(
                "protect",
                "Winterschutz / Überwinterung" if is_de else "Winter Protection",
                months=months,
                notes=" ".join(care_buckets["protect"][1]),
            )
        )
    if care_buckets["repot"][1]:
        months = sorted(set(care_buckets["repot"][0]))[:2] or [3, 4]
        extracted_rules.append(
            _make_rule(
                "repot",
                "Umtopfen prüfen" if is_de else "Check Repotting",
                months=months,
                repeat_years=2,
                notes=" ".join(care_buckets["repot"][1]),
            )
        )

    if extracted_rules:
        return detected_type, extracted_rules
    return detected_type, default_rules_for_type(detected_type, full_text[:1000], language=language)


# ---------------------------------------------------------------------------
# 1. Wikipedia (keyless, DE & EN, with strict plant/garden filtering)
# ---------------------------------------------------------------------------

_WIKI_EXCLUDE_MARKERS: tuple[str, ...] = (
    "begriffsklärung",
    "disambiguation",
    "may refer to",
    "steht für:",
    "schauspieler",
    "schauspielerin",
    "politiker",
    "sänger",
    "sängerin",
    "schriftsteller",
    "journalist",
    "journalistin",
    "bundeskanzler",
    "ddr-bürger",
    "filmtitel",
    "spielfilm",
    "fernsehserie",
    "seifenoper",
    "musikgruppe",
    "band (",
    "konzentrationslager",
    "unternehmen",
    "markenname",
    "süßware",
    "barkultur",
    "farbname",
    "tierart",
    "vogelart",
    "insekt",
    "käfer",
    "schmetterling",
    "falter",
    "säugetier",
    "fischart",
    "reptil",
    "amphibie",
    "pilzart",
    "ständerpilz",
    "schlauchpilz",
    "bakterie",
    "animal",
    "insect",
    "beetle",
    "butterfly",
    "bird",
    "mammal",
    "fungus",
    "mushroom",
    "arthropoda",
    "lepidoptera",
    "coleoptera",
    "fungi",
)

_WIKI_PLANT_MARKERS: tuple[str, ...] = (
    "pflanzenart",
    "pflanzengattung",
    "pflanzenfamilie",
    "pflanzenunterfamilie",
    "pflanzenhybride",
    "pflanzen",
    "gewächse",
    "bedecktsamer",
    "samenpflanzen",
    "blütenpflanze",
    "zierpflanze",
    "nutzpflanze",
    "heilpflanze",
    "arzneipflanze",
    "gewürzpflanze",
    "zimmerpflanze",
    "balkonpflanze",
    "gartenpflanze",
    "sorte des",
    "sorte der",
    "apfelsorte",
    "kirschsorte",
    "obstsorte",
    "rosensorte",
    "kernobst",
    "steinobst",
    "beerenobst",
    "gemüse",
    "strauch",
    "halbstrauch",
    "kleinstrauch",
    "baum",
    "staude",
    "kraut",
    "süßgräser",
    "rasen",
    "grünfläche",
    "hecke",
    "sukkulente",
    "palme",
    "farn",
    "species of flowering plant",
    "species of plant",
    "genus of",
    "plant family",
    "ornamental plant",
    "perennial",
    "shrub",
    "herb",
    "vegetable",
    "houseplant",
    "cultivar",
    "lawn",
    "turf",
)


def is_plant_wikipedia_page(
    title: str,
    extract: str,
    categories: list[str],
    *,
    has_taxobox: bool = False,
) -> tuple[bool, int]:
    """Return (is_plant, relevance_score) for a Wikipedia search candidate."""
    hay = f"{title} {extract} {' '.join(categories)}".lower()
    if any(bad in hay for bad in _WIKI_EXCLUDE_MARKERS):
        return False, -100
    # Biographical birth/death markers like "(* 1956"
    if re.search(r"\(\*\s*\d{4}", extract):
        return False, -100

    plant_hits = sum(1 for good in _WIKI_PLANT_MARKERS if good in hay)
    if plant_hits == 0:
        return False, 0

    score = plant_hits * 10
    if has_taxobox:
        score += 20
    if any(k in hay for k in ("pflanzenart", "pflanzengattung", "zierpflanze", "nutzpflanze", "apfelsorte", "species of")):
        score += 15
    return True, score


async def _wiki_query(
    session: aiohttp.ClientSession,
    url: str,
    gsrsearch: str,
    limit: int,
) -> list[dict[str, Any]]:
    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": gsrsearch,
        "gsrlimit": str(limit),
        "prop": "extracts|pageimages|info|categories",
        "exintro": "1",
        "explaintext": "1",
        "exsentences": "3",
        "inprop": "url",
        "piprop": "thumbnail",
        "pithumbsize": "240",
        "cllimit": "25",
        "format": "json",
    }
    async with session.get(
        url,
        params=params,
        headers={"User-Agent": USER_AGENT},
        timeout=aiohttp.ClientTimeout(total=12),
    ) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Wikipedia HTTP {resp.status}")
        data = await resp.json()
    pages = list((data.get("query") or {}).get("pages", {}).values())
    pages.sort(key=lambda p: p.get("index", 999))
    return pages


async def search_wikipedia(
    hass: HomeAssistant,
    query: str,
    *,
    language: str = "de",
    limit: int = 8,
    filter_plants: bool = True,
) -> list[dict[str, Any]]:
    """Search Wikipedia articles with dual botanical query + strict plant/garden filtering."""
    lang = "de" if language.lower().startswith("de") else "en"
    session = async_get_clientsession(hass)
    url = f"https://{lang}.wikipedia.org/w/api.php"

    if filter_plants:
        taxobox_tpl = "Taxobox" if lang == "de" else "Speciesbox"
        fetch_n = max(12, limit * 2)
        taxobox_pages, general_pages = await asyncio.gather(
            _wiki_query(session, url, f'{query} hastemplate:"{taxobox_tpl}"', fetch_n),
            _wiki_query(session, url, query, fetch_n),
            return_exceptions=True,
        )
        if isinstance(taxobox_pages, Exception) and isinstance(general_pages, Exception):
            raise general_pages
        taxobox_list = [] if isinstance(taxobox_pages, Exception) else taxobox_pages
        general_list = [] if isinstance(general_pages, Exception) else general_pages

        merged: dict[int, tuple[dict[str, Any], bool, int]] = {}
        for idx, p in enumerate(general_list):
            merged[int(p["pageid"])] = (p, False, idx)
        for idx, p in enumerate(taxobox_list):
            pid = int(p["pageid"])
            if pid in merged:
                merged[pid] = (merged[pid][0], True, min(merged[pid][2], idx))
            else:
                merged[pid] = (p, True, idx)

        scored: list[tuple[int, int, dict[str, Any]]] = []
        q_low = query.strip().lower()
        for p, has_taxobox, orig_idx in merged.values():
            title = str(p.get("title") or "")
            extract = str(p.get("extract") or "").strip()
            cats = [c.get("title", "") for c in p.get("categories") or []]
            ok, score = is_plant_wikipedia_page(title, extract, cats, has_taxobox=has_taxobox)
            if not ok:
                continue
            if q_low in title.lower():
                score += 12
            if title.lower().startswith(q_low):
                score += 8
            scored.append((score, orig_idx, p))

        scored.sort(key=lambda item: (-item[0], item[1]))
        selected_pages = [p for _, _, p in scored[:limit]]
    else:
        selected_pages = (await _wiki_query(session, url, query, limit))[:limit]

    hits: list[dict[str, Any]] = []
    for p in selected_pages:
        title = str(p.get("title") or "")
        extract = str(p.get("extract") or "").strip()
        plant_type = _detect_plant_type_from_text(f"{title} {extract}")
        hits.append(
            {
                "source": "wikipedia",
                "source_id": f"{lang}:{p.get('pageid')}",
                "common_name": title,
                "scientific_name": "",
                "category": plant_type,
                "summary": extract[:280],
                "image_url": (p.get("thumbnail") or {}).get("source", ""),
                "source_url": p.get("fullurl", ""),
                "details_ready": True,
                "_raw": {
                    "title": title,
                    "extract": extract,
                    "fullurl": p.get("fullurl", ""),
                    "plant_type": plant_type,
                },
            }
        )
    return hits


async def fetch_wikipedia_draft(
    hass: HomeAssistant,
    source_id: str,
    *,
    language: str = "de",
) -> dict[str, Any]:
    """Fetch full Wikipedia page summary for a given `<lang>:<pageid>`."""
    if ":" in source_id:
        lang, page_id = source_id.split(":", 1)
    else:
        lang, page_id = ("de" if language.startswith("de") else "en"), source_id
    session = async_get_clientsession(hass)
    url = f"https://{lang}.wikipedia.org/w/api.php"
    params = {
        "action": "query",
        "pageids": page_id,
        "prop": "extracts|pageimages|info",
        "explaintext": "1",
        "exsectionformat": "plain",
        "exchars": "7000",
        "inprop": "url",
        "piprop": "thumbnail",
        "pithumbsize": "320",
        "format": "json",
    }
    async with session.get(
        url,
        params=params,
        headers={"User-Agent": USER_AGENT},
        timeout=aiohttp.ClientTimeout(total=12),
    ) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Wikipedia HTTP {resp.status}")
        data = await resp.json()

    page = (data.get("query") or {}).get("pages", {}).get(str(page_id))
    if not page:
        raise ValueError(f"Wikipedia page {source_id} not found")
    title = str(page.get("title") or source_id)
    extract = str(page.get("extract") or "").strip()
    detected_type = _detect_plant_type_from_text(f"{title} {extract[:1200]}")
    plant_type, rules = _extract_wikipedia_care_rules(
        title, extract, detected_type, language=language
    )
    intro_only = extract.split("\n\n", 1)[0][:500]
    return {
        "name": title,
        "plant_type": plant_type,
        "notes": f"{intro_only}\nQuelle: {page.get('fullurl', '')}".strip(),
        "source": "wikipedia",
        "source_id": source_id,
        "source_url": page.get("fullurl", ""),
        "image_url": (page.get("thumbnail") or {}).get("source", ""),
        "rules": rules,
    }


# ---------------------------------------------------------------------------
# 2. OpenPlantDB (45k+ CC0 species, keyless, locally cached index)
# ---------------------------------------------------------------------------


def _compact_openplantdb_record(rec: dict[str, Any]) -> dict[str, Any]:
    return {
        "slug": rec.get("slug", ""),
        "common_name": rec.get("common_name", ""),
        "scientific_name": rec.get("scientific_name", ""),
        "category": rec.get("category", ""),
        "subcategory": rec.get("subcategory", ""),
        "season": rec.get("season", ""),
        "sow_method": rec.get("sow_method", ""),
        "frost_tolerance": rec.get("frost_tolerance", ""),
        "planting": rec.get("planting") or {},
        "sun": rec.get("sun", ""),
        "water": rec.get("water", ""),
        "directions": rec.get("directions", ""),
    }


def _read_cache_file(path: Path) -> list[dict[str, Any]] | None:
    if not path.exists():
        return None
    stat = path.stat()
    if time.time() - stat.st_mtime > OPENPLANTDB_CACHE_MAX_AGE_S:
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _write_cache_file(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")


async def _ensure_openplantdb_index(hass: HomeAssistant, *, force_refresh: bool = False) -> list[dict[str, Any]]:
    async with _OPENPLANTDB_LOCK:
        if not force_refresh and _OPENPLANTDB_MEMORY["items"] is not None:
            return _OPENPLANTDB_MEMORY["items"]

        cache_path = Path(hass.config.path(".storage", "plant_care_calendar_openplantdb.json"))
        if not force_refresh:
            cached = await hass.async_add_executor_job(_read_cache_file, cache_path)
            if cached is not None:
                _OPENPLANTDB_MEMORY["items"] = cached
                _OPENPLANTDB_MEMORY["loaded_at"] = time.time()
                return cached

        session = async_get_clientsession(hass)
        async with session.get(
            OPENPLANTDB_URL,
            headers={"User-Agent": USER_AGENT},
            timeout=aiohttp.ClientTimeout(total=60),
        ) as resp:
            if resp.status != 200:
                raise RuntimeError(f"OpenPlantDB download failed: HTTP {resp.status}")
            raw_text = await resp.text()

        def _parse_and_trim(text: str) -> list[dict[str, Any]]:
            parsed = json.loads(text)
            return [_compact_openplantdb_record(r) for r in parsed if isinstance(r, dict) and r.get("slug")]

        compact = await hass.async_add_executor_job(_parse_and_trim, raw_text)
        await hass.async_add_executor_job(_write_cache_file, cache_path, compact)
        _OPENPLANTDB_MEMORY["items"] = compact
        _OPENPLANTDB_MEMORY["loaded_at"] = time.time()
        return compact


def _openplantdb_record_to_draft(rec: dict[str, Any], *, language: str = "de") -> dict[str, Any]:
    is_de = language.lower().startswith("de")
    cat = (rec.get("category") or "").lower()
    sub = (rec.get("subcategory") or "").lower()
    if cat in ("fruit",):
        plant_type = "tree"
    elif cat in ("berry",):
        plant_type = "shrub"
    elif cat in ("flower",):
        plant_type = "perennial"
    elif cat in ("vegetable", "herb"):
        plant_type = "vegetable"
    else:
        plant_type = "custom"

    rules: list[dict[str, Any]] = []

    # Compute Central European planting month window from planting.anchor + weeks_from_anchor
    planting = rec.get("planting") or {}
    anchor = (planting.get("anchor") or "spring").lower()
    weeks = planting.get("weeks_from_anchor") or {}
    w_min = weeks.get("min")
    w_max = weeks.get("max")
    ref_date = date(date.today().year, 10, 15) if "fall" in anchor or "first" in anchor else date(date.today().year, 4, 15)
    plant_months: list[int] = []
    if w_min is not None or w_max is not None:
        d1 = ref_date + timedelta(weeks=float(w_min if w_min is not None else w_max))
        d2 = ref_date + timedelta(weeks=float(w_max if w_max is not None else w_min))
        if d1 > d2:
            d1, d2 = d2, d1
        m_set = set()
        cur = d1
        while cur <= d2 and len(m_set) < 6:
            m_set.add(cur.month)
            cur += timedelta(days=20)
        m_set.add(d2.month)
        plant_months = sorted(m_set)
    else:
        plant_months = [4, 5]

    sow_label = rec.get("sow_method") or "Pflanzung"
    rules.append(
        _make_rule(
            "custom",
            f"Aussaat / Pflanzung ({sow_label})" if is_de else f"Planting ({sow_label})",
            months=plant_months,
            notes=str(planting.get("note") or ""),
        )
    )

    water = (rec.get("water") or "moderate").lower()
    water_days = 3 if "high" in water else 14 if "low" in water else 7
    rules.append(
        _make_rule(
            "water",
            "Gießen" if is_de else "Watering",
            schedule_mode=SCHEDULE_INTERVAL,
            interval_days=water_days,
            active_months=[4, 5, 6, 7, 8, 9],
            lead_days=1,
            notes=f"Wasserbedarf laut OpenPlantDB: {rec.get('water') or 'moderate'}",
        )
    )

    rules.append(
        _make_rule(
            "fertilize",
            "Düngen (Wachstumsphase)" if is_de else "Growing-Season Fertilizing",
            months=[4, 6] if plant_type != "vegetable" else [5, 7],
        )
    )

    frost = (rec.get("frost_tolerance") or "").lower()
    if frost in ("tender", "half-hardy") and (rec.get("season") or "").lower() == "perennial":
        rules.append(
            _make_rule(
                "protect",
                "Winterschutz anbringen" if is_de else "Winter Protection",
                months=[10, 11],
                notes=f"Frosttoleranz: {frost}",
            )
        )

    notes_parts = [
        f"Botanisch: {rec.get('scientific_name')}" if rec.get("scientific_name") else "",
        f"Kategorie: {cat}" + (f" ({sub})" if sub else ""),
        f"Sonne: {rec.get('sun') or '—'} | Wasser: {rec.get('water') or '—'} | Frost: {rec.get('frost_tolerance') or '—'}",
        str(rec.get("directions") or "").strip(),
        f"Quelle: OpenPlantDB ({rec.get('slug')})",
    ]
    return {
        "name": rec.get("common_name") or rec.get("slug"),
        "plant_type": plant_type,
        "notes": "\n".join(p for p in notes_parts if p),
        "source": "openplantdb",
        "source_id": rec.get("slug"),
        "source_url": f"https://github.com/cwfrazier1/openplantdb/blob/main/data/plants.json",
        "image_url": "",
        "rules": rules,
    }


async def search_openplantdb(
    hass: HomeAssistant,
    query: str,
    *,
    limit: int = 12,
    force_refresh: bool = False,
) -> list[dict[str, Any]]:
    """Search the locally cached CC0 OpenPlantDB index."""
    items = await _ensure_openplantdb_index(hass, force_refresh=force_refresh)
    q = query.strip().lower()
    matches: list[tuple[int, dict[str, Any]]] = []
    for rec in items:
        cname = rec["common_name"].lower()
        sname = rec["scientific_name"].lower()
        cat = f"{rec['category']} {rec['subcategory']}".lower()
        if q in cname or q in sname or q in cat:
            score = 0 if cname.startswith(q) else 1 if q in cname else 2
            matches.append((score, rec))
            if len(matches) >= limit * 4:
                break
    matches.sort(key=lambda pair: (pair[0], len(pair[1]["common_name"]), pair[1]["common_name"]))
    hits: list[dict[str, Any]] = []
    for _, rec in matches[:limit]:
        hits.append(
            {
                "source": "openplantdb",
                "source_id": rec["slug"],
                "common_name": rec["common_name"],
                "scientific_name": rec["scientific_name"],
                "category": f"{rec['category']} / {rec['subcategory']}".strip(" /"),
                "summary": (rec.get("directions") or "")[:240],
                "image_url": "",
                "source_url": "https://github.com/cwfrazier1/openplantdb",
                "details_ready": True,
            }
        )
    return hits


async def fetch_openplantdb_draft(
    hass: HomeAssistant,
    slug: str,
    *,
    language: str = "de",
) -> dict[str, Any]:
    items = await _ensure_openplantdb_index(hass)
    for rec in items:
        if rec["slug"] == slug:
            return _openplantdb_record_to_draft(rec, language=language)
    raise ValueError(f"OpenPlantDB slug not found: {slug}")


# ---------------------------------------------------------------------------
# 3. Perenual (optional API key)
# ---------------------------------------------------------------------------


async def search_perenual(
    hass: HomeAssistant,
    query: str,
    api_key: str,
    *,
    limit: int = 10,
) -> list[dict[str, Any]]:
    if not api_key:
        return []
    session = async_get_clientsession(hass)
    url = "https://perenual.com/api/v2/species-list"
    async with session.get(
        url,
        params={"key": api_key, "q": query},
        headers={"User-Agent": USER_AGENT},
        timeout=aiohttp.ClientTimeout(total=12),
    ) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Perenual HTTP {resp.status}")
        data = await resp.json()

    hits: list[dict[str, Any]] = []
    for item in (data.get("data") or [])[:limit]:
        sci = item.get("scientific_name") or []
        sci_str = sci[0] if isinstance(sci, list) and sci else str(sci or "")
        img = (item.get("default_image") or {}).get("thumbnail") or ""
        hits.append(
            {
                "source": "perenual",
                "source_id": str(item["id"]),
                "common_name": item.get("common_name") or sci_str or str(item["id"]),
                "scientific_name": sci_str,
                "category": item.get("cycle") or "plant",
                "summary": f"Watering: {item.get('watering') or '—'} | Sun: {', '.join(item.get('sunlight') or [])}",
                "image_url": img,
                "source_url": f"https://perenual.com/plant-species-database-finder/species/{item['id']}",
                "details_ready": False,
            }
        )
    return hits


async def fetch_perenual_draft(
    hass: HomeAssistant,
    species_id: str,
    api_key: str,
    *,
    language: str = "de",
) -> dict[str, Any]:
    if not api_key:
        raise ValueError("Perenual API key is not configured")
    is_de = language.lower().startswith("de")
    session = async_get_clientsession(hass)
    url = f"https://perenual.com/api/v2/species/details/{quote(species_id)}"
    async with session.get(
        url,
        params={"key": api_key},
        headers={"User-Agent": USER_AGENT},
        timeout=aiohttp.ClientTimeout(total=12),
    ) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Perenual details HTTP {resp.status}")
        d = await resp.json()

    name = str(d.get("common_name") or species_id).title()
    sci = d.get("scientific_name") or []
    sci_str = sci[0] if isinstance(sci, list) and sci else str(sci or "")
    ptype_raw = f"{d.get('type') or ''} {d.get('cycle') or ''} {' '.join(d.get('attracts') or [])}"
    plant_type = _detect_plant_type_from_text(f"{name} {ptype_raw}")
    if d.get("indoor"):
        plant_type = "houseplant"

    rules: list[dict[str, Any]] = []
    pruning_raw = d.get("pruning_month") or []
    pruning_months = sorted(
        {MONTH_NAME_MAP[str(m).strip().lower()] for m in pruning_raw if str(m).strip().lower() in MONTH_NAME_MAP}
    )
    if pruning_months:
        rules.append(
            _make_rule(
                "prune",
                "Schneiden (Perenual-Empfehlung)" if is_de else "Pruning",
                months=pruning_months,
            )
        )

    watering_raw = str(d.get("watering") or "Average").lower()
    w_days = 4 if "frequent" in watering_raw else 14 if "minimum" in watering_raw else 7
    rules.append(
        _make_rule(
            "water",
            "Gießen" if is_de else "Watering",
            schedule_mode=SCHEDULE_INTERVAL,
            interval_days=w_days,
            active_months=list(range(1, 13)) if d.get("indoor") else [4, 5, 6, 7, 8, 9],
            lead_days=1,
            notes=f"Perenual Watering: {d.get('watering') or 'Average'}",
        )
    )
    rules.append(
        _make_rule(
            "fertilize",
            "Düngen" if is_de else "Fertilizing",
            months=[4, 6] if not d.get("indoor") else [3, 5, 7, 9],
        )
    )

    notes_parts = [
        f"Botanisch: {sci_str}" if sci_str else "",
        f"Licht: {', '.join(d.get('sunlight') or [])}" if d.get("sunlight") else "",
        str(d.get("description") or "")[:450],
        f"Quelle: Perenual #{species_id}",
    ]
    return {
        "name": name,
        "plant_type": plant_type,
        "notes": "\n".join(p for p in notes_parts if p),
        "source": "perenual",
        "source_id": species_id,
        "source_url": f"https://perenual.com/plant-species-database-finder/species/{species_id}",
        "image_url": (d.get("default_image") or {}).get("medium_url") or "",
        "rules": rules,
    }


# ---------------------------------------------------------------------------
# 4. OpenPlantbook (optional Client ID + Secret)
# ---------------------------------------------------------------------------


async def _get_openplantbook_token(hass: HomeAssistant, client_id: str, client_secret: str) -> str:
    if (
        _OPB_TOKEN_CACHE["token"]
        and _OPB_TOKEN_CACHE["client_id"] == client_id
        and time.time() < _OPB_TOKEN_CACHE["expires_at"] - 60
    ):
        return _OPB_TOKEN_CACHE["token"]

    session = async_get_clientsession(hass)
    async with session.post(
        "https://open.plantbook.io/api/v1/token/",
        json={"client_id": client_id, "client_secret": client_secret},
        headers={"User-Agent": USER_AGENT},
        timeout=aiohttp.ClientTimeout(total=12),
    ) as resp:
        if resp.status != 200:
            raise RuntimeError(f"OpenPlantbook auth HTTP {resp.status}")
        data = await resp.json()

    token = data["access_token"]
    expires = int(data.get("expires_in") or 3600)
    _OPB_TOKEN_CACHE.update({"token": token, "expires_at": time.time() + expires, "client_id": client_id})
    return token


async def search_openplantbook(
    hass: HomeAssistant,
    query: str,
    client_id: str,
    client_secret: str,
    *,
    limit: int = 10,
) -> list[dict[str, Any]]:
    if not client_id or not client_secret:
        return []
    token = await _get_openplantbook_token(hass, client_id, client_secret)
    session = async_get_clientsession(hass)
    async with session.get(
        "https://open.plantbook.io/api/v1/plant/search/",
        params={"alias": query},
        headers={"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT},
        timeout=aiohttp.ClientTimeout(total=12),
    ) as resp:
        if resp.status != 200:
            raise RuntimeError(f"OpenPlantbook search HTTP {resp.status}")
        data = await resp.json()

    results = data.get("results") or (data if isinstance(data, list) else [])
    hits: list[dict[str, Any]] = []
    for item in results[:limit]:
        pid = str(item.get("pid") or item.get("alias") or "")
        hits.append(
            {
                "source": "openplantbook",
                "source_id": pid,
                "common_name": str(item.get("display_pid") or pid),
                "scientific_name": pid,
                "category": "houseplant",
                "summary": f"OpenPlantbook Profil ({pid})",
                "image_url": item.get("image_url") or "",
                "source_url": f"https://open.plantbook.io/",
                "details_ready": False,
            }
        )
    return hits


async def fetch_openplantbook_draft(
    hass: HomeAssistant,
    pid: str,
    client_id: str,
    client_secret: str,
    *,
    language: str = "de",
) -> dict[str, Any]:
    if not client_id or not client_secret:
        raise ValueError("OpenPlantbook credentials are not configured")
    is_de = language.lower().startswith("de")
    token = await _get_openplantbook_token(hass, client_id, client_secret)
    session = async_get_clientsession(hass)
    lang = "de" if is_de else "en"
    async with session.get(
        f"https://open.plantbook.io/api/v1/plant/detail/{quote(pid)}/",
        params={"lang": lang},
        headers={"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT},
        timeout=aiohttp.ClientTimeout(total=12),
    ) as resp:
        if resp.status != 200:
            raise RuntimeError(f"OpenPlantbook detail HTTP {resp.status}")
        d = await resp.json()

    min_m = d.get("min_soil_moist")
    max_m = d.get("max_soil_moist")
    water_days = 5 if (min_m is not None and min_m >= 30) else 10 if (min_m is not None and min_m <= 15) else 7

    rules = [
        _make_rule(
            "water",
            "Gießen & Bodenfeuchte prüfen" if is_de else "Watering",
            schedule_mode=SCHEDULE_INTERVAL,
            interval_days=water_days,
            active_months=list(range(1, 13)),
            lead_days=1,
            notes=f"Ziel-Bodenfeuchte: {min_m}–{max_m} %" if min_m is not None else "",
        ),
        _make_rule(
            "fertilize",
            "Flüssigdüngen" if is_de else "Liquid Fertilizing",
            schedule_mode=SCHEDULE_INTERVAL,
            interval_days=14,
            active_months=[3, 4, 5, 6, 7, 8, 9],
            lead_days=3,
            notes=f"Ziel-Leitwert (EC): {d.get('min_soil_ec')}–{d.get('max_soil_ec')} µS/cm"
            if d.get("min_soil_ec") is not None
            else "",
        ),
        _make_rule(
            "repot",
            "Umtopfen prüfen" if is_de else "Check Repotting",
            months=[3, 4],
            repeat_years=2,
        ),
    ]
    notes = (
        f"OpenPlantbook: {d.get('display_pid') or pid}\n"
        f"Temp: {d.get('min_temp')}–{d.get('max_temp')} °C | "
        f"Licht: {d.get('min_light_lux')}–{d.get('max_light_lux')} lx | "
        f"Bodenfeuchte: {min_m}–{max_m} %"
    )
    return {
        "name": str(d.get("display_pid") or pid),
        "plant_type": "houseplant",
        "notes": notes,
        "source": "openplantbook",
        "source_id": pid,
        "source_url": "https://open.plantbook.io/",
        "image_url": d.get("image_url") or "",
        "rules": rules,
    }


# ---------------------------------------------------------------------------
# Unified Dispatcher
# ---------------------------------------------------------------------------


async def search_public_sources(
    hass: HomeAssistant,
    query: str,
    *,
    source: str = "all",
    language: str = "de",
    perenual_api_key: str = "",
    openplantbook_client_id: str = "",
    openplantbook_client_secret: str = "",
    limit: int = 8,
    force_refresh_openplantdb: bool = False,
    filter_plants: bool = True,
) -> dict[str, Any]:
    """Query one or all enabled public plant sources and return unified hits + non-fatal source errors."""
    q = query.strip()
    if not q:
        return {"hits": [], "errors": {}, "enabled_sources": []}

    tasks: dict[str, Any] = {}
    if source in ("all", "wikipedia"):
        tasks["wikipedia"] = search_wikipedia(
            hass,
            q,
            language=language,
            limit=limit,
            filter_plants=filter_plants,
        )
    if source in ("all", "openplantdb"):
        tasks["openplantdb"] = search_openplantdb(hass, q, limit=limit, force_refresh=force_refresh_openplantdb)
    if source in ("all", "perenual") and perenual_api_key:
        tasks["perenual"] = search_perenual(hass, q, perenual_api_key, limit=limit)
    if source in ("all", "openplantbook") and openplantbook_client_id and openplantbook_client_secret:
        tasks["openplantbook"] = search_openplantbook(
            hass, q, openplantbook_client_id, openplantbook_client_secret, limit=limit
        )

    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
    hits: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    for src_name, res in zip(tasks.keys(), results):
        if isinstance(res, Exception):
            _LOGGER.warning("Public plant source '%s' search failed: %s", src_name, res)
            errors[src_name] = str(res)
        else:
            hits.extend(res)

    return {
        "hits": hits,
        "errors": errors,
        "enabled_sources": list(tasks.keys()),
    }


async def preview_public_plant_draft(
    hass: HomeAssistant,
    source: str,
    source_id: str,
    *,
    language: str = "de",
    perenual_api_key: str = "",
    openplantbook_client_id: str = "",
    openplantbook_client_secret: str = "",
) -> dict[str, Any]:
    """Fetch full species metadata and convert it into an editable Plant draft."""
    if source == "wikipedia":
        return await fetch_wikipedia_draft(hass, source_id, language=language)
    if source == "openplantdb":
        return await fetch_openplantdb_draft(hass, source_id, language=language)
    if source == "perenual":
        return await fetch_perenual_draft(hass, source_id, perenual_api_key, language=language)
    if source == "openplantbook":
        return await fetch_openplantbook_draft(
            hass, source_id, openplantbook_client_id, openplantbook_client_secret, language=language
        )
    raise ValueError(f"Unsupported public source: {source}")
