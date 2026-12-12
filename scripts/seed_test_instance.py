"""Seed and verify the local Home Assistant test instance for Plant Care Calendar."""

from __future__ import annotations

import asyncio
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from typing import Any

import aiohttp

BASE_URL = "http://127.0.0.1:8124"
WS_URL = "ws://127.0.0.1:8124/api/websocket"
TEST_USER = "dev"
TEST_PASS = "dev-test-123"


def _req(path: str, method: str = "GET", body: dict | None = None, token: str | None = None) -> Any:
    headers: dict[str, str] = {}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{BASE_URL}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode()
        return json.loads(raw) if raw else {}


def _wait_for_ha() -> None:
    for _ in range(90):
        try:
            _req("/api/onboarding")
            return
        except urllib.error.HTTPError as err:
            if err.code in (401, 404):
                return
            time.sleep(1)
        except Exception:
            time.sleep(1)
    raise RuntimeError(f"Home Assistant did not respond on {BASE_URL} within 90s")


def _authenticate() -> str:
    try:
        steps = _req("/api/onboarding")
        done_map = {s["step"]: s["done"] for s in steps}
    except urllib.error.HTTPError as err:
        if err.code != 404:
            raise
        done_map = {"user": True, "core_config": True, "analytics": True}
    auth_code = None

    if not done_map.get("user"):
        res = _req(
            "/api/onboarding/users",
            method="POST",
            body={
                "client_id": BASE_URL + "/",
                "name": "Test Admin",
                "username": TEST_USER,
                "password": TEST_PASS,
                "language": "de",
            },
        )
        auth_code = res["auth_code"]

    if auth_code is None:
        flow = _req(
            "/auth/login_flow",
            method="POST",
            body={"client_id": BASE_URL + "/", "handler": ["homeassistant", None], "redirect_uri": BASE_URL + "/"},
        )
        res = _req(
            f"/auth/login_flow/{flow['flow_id']}",
            method="POST",
            body={"client_id": BASE_URL + "/", "username": TEST_USER, "password": TEST_PASS},
        )
        auth_code = res["result"]

    form = urllib.parse.urlencode(
        {"grant_type": "authorization_code", "code": auth_code, "client_id": BASE_URL + "/"}
    ).encode()
    req = urllib.request.Request(f"{BASE_URL}/auth/token", data=form, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        token = json.loads(resp.read().decode())["access_token"]

    if not done_map.get("core_config"):
        _req("/api/onboarding/core_config", method="POST", body={}, token=token)
    if not done_map.get("analytics"):
        _req("/api/onboarding/analytics", method="POST", body={}, token=token)
    return token


def _ensure_config_entry(token: str) -> str:
    entries = _req("/api/config/config_entries/entry", token=token)
    for entry in entries:
        if entry["domain"] == "plant_care_calendar":
            return entry["entry_id"]

    flow = _req(
        "/api/config/config_entries/flow",
        method="POST",
        body={"handler": "plant_care_calendar"},
        token=token,
    )
    res = _req(
        f"/api/config/config_entries/flow/{flow['flow_id']}",
        method="POST",
        body={
            "title": "Pflanzenpflege",
            "language": "de",
            "per_plant_devices": True,
            "default_lead_days": 7,
            "temperature_entity": "sensor.garten_aussentemperatur",
        },
        token=token,
    )
    return res["result"]["entry_id"]


async def _ws_seed_and_verify(token: str) -> dict[str, Any]:
    async with aiohttp.ClientSession() as session:
        async with session.ws_connect(WS_URL) as ws:
            hello = await ws.receive_json()
            assert hello["type"] == "auth_required"
            await ws.send_json({"type": "auth", "access_token": token})
            auth_ok = await ws.receive_json()
            assert auth_ok["type"] == "auth_ok", auth_ok

            msg_id = 1

            async def call_ws(cmd_type: str, **payload: Any) -> Any:
                nonlocal msg_id
                cur = msg_id
                msg_id += 1
                await ws.send_json({"id": cur, "type": cmd_type, **payload})
                while True:
                    resp = await ws.receive_json()
                    if resp.get("id") == cur:
                        if not resp.get("success", False):
                            raise RuntimeError(f"WS error on {cmd_type}: {resp}")
                        return resp.get("result")

            dash = await call_ws("plant_care_calendar/get_dashboard")
            if dash["counts"]["plants"] == 0:
                today = date.today()
                yesterday = (today - timedelta(days=1)).isoformat()

                # 1. Hauptrasen (180 m²)
                lawn = (
                    await call_ws(
                        "plant_care_calendar/instantiate_template",
                        template_id="lawn_sport",
                        name="Hauptrasen",
                        area_id="hauptgarten",
                        area_sqm=180.0,
                    )
                )["plant"]

                # Log spring fertilizing & scarifying in history for matrix richness
                await call_ws(
                    "plant_care_calendar/complete_task",
                    plant_id=lawn["plant_id"],
                    rule_id=lawn["rules"][0]["rule_id"],
                    performed_at=f"{today.year}-03-20",
                    amount_used="6.3 kg",
                    note="Frühjahrsdüngung gleichmäßig ausgebracht",
                )

                # 2. Vorgarten-Zierrasen (65 m²)
                await call_ws(
                    "plant_care_calendar/instantiate_template",
                    template_id="lawn_ornamental",
                    name="Vorgarten-Zierrasen",
                    area_id="vorgarten",
                    area_sqm=65.0,
                )

                # 3. Rosen, Apfelbaum, Kirschlorbeer
                await call_ws(
                    "plant_care_calendar/instantiate_template",
                    template_id="rose_shrub",
                    name="Kletter- & Beetrosen",
                    area_id="vorgarten",
                )
                await call_ws(
                    "plant_care_calendar/instantiate_template",
                    template_id="fruit_apple_pear",
                    name="Apfelbaum Elstar",
                    area_id="hauptgarten",
                )
                await call_ws(
                    "plant_care_calendar/instantiate_template",
                    template_id="hedge_laurel",
                    name="Kirschlorbeer-Hecke",
                    area_id="hauptgarten",
                )

                # 4. Bauernhortensie with an immediate due & overdue task for live demonstration
                await call_ws(
                    "plant_care_calendar/upsert_plant",
                    plant={
                        "name": "Bauernhortensie",
                        "plant_type": "shrub",
                        "area_id": "vorgarten",
                        "notes": "Blau blühend am Nordbeet – nicht radikal zurückschneiden",
                        "rules": [
                            {
                                "care_type": "fertilize",
                                "title": "Hortensiendünger & Alaun geben",
                                "schedule_mode": "interval",
                                "interval_days": 45,
                                "active_months": [3, 4, 5, 6, 7, 8, 9, 10, 11, 12],
                                "anchor_date": yesterday,
                                "lead_days": 7,
                                "product": "Hortensiendünger Spezial",
                                "dosage_text": "60 g pro Strauch",
                                "notes": "Gut angießen",
                            },
                            {
                                "care_type": "prune",
                                "title": "Alte Blütenstände ausputzen",
                                "schedule_mode": "seasonal_windows",
                                "months": [3, 4],
                                "lead_days": 7,
                            },
                        ],
                    },
                )

                # 5. Monstera with watering due today
                await call_ws(
                    "plant_care_calendar/upsert_plant",
                    plant={
                        "name": "Monstera Deliciosa",
                        "plant_type": "houseplant",
                        "area_id": "innenbereich",
                        "notes": "Heller Standort ohne pralle Mittagssonne",
                        "rules": [
                            {
                                "care_type": "water",
                                "title": "Gießen & Substrat prüfen",
                                "schedule_mode": "interval",
                                "interval_days": 7,
                                "active_months": list(range(1, 13)),
                                "anchor_date": today.isoformat(),
                                "lead_days": 2,
                                "notes": "Zimmerwarmes, kalkarmes Wasser",
                            },
                            {
                                "care_type": "fertilize",
                                "title": "Flüssigdüngen",
                                "schedule_mode": "interval",
                                "interval_days": 14,
                                "active_months": [3, 4, 5, 6, 7, 8, 9],
                                "anchor_date": today.isoformat(),
                                "lead_days": 3,
                                "product": "Grünpflanzen-Flüssigdünger",
                            },
                        ],
                    },
                )

                dash = await call_ws("plant_care_calendar/get_dashboard")
            return dash


def main() -> None:
    _wait_for_ha()
    token = _authenticate()
    entry_id = _ensure_config_entry(token)
    dash = asyncio.run(_ws_seed_and_verify(token))

    # Verify static JS asset and core HA entities + service
    with urllib.request.urlopen(f"{BASE_URL}/plant_care_calendar_static/plant-care-panel.js", timeout=10) as r:
        assert r.status == 200

    states = {s["entity_id"]: s for s in _req("/api/states", token=token)}
    svc_resp = _req(
        "/api/services/plant_care_calendar/get_tasks?return_response",
        method="POST",
        body={"plant_name": "Hauptrasen", "status": "all", "include_history": True},
        token=token,
    )
    print(
        json.dumps(
            {
                "entry_id": entry_id,
                "plants": dash["counts"]["plants"],
                "open_tasks": dash["counts"]["open"],
                "overdue": dash["counts"]["overdue"],
                "due": dash["counts"]["due"],
                "weather_banner": dash["weather_banner"],
                "calendar_exists": "calendar.pflanzenpflege" in states,
                "todo_exists": "todo.pflanzenpflege" in states,
                "due_sensor_state": states.get("sensor.pflanzenpflege_faellige_aufgaben", {}).get("state"),
                "hauptrasen_next": states.get("sensor.hauptrasen_naechste_aufgabe", {}).get("state"),
                "get_tasks_hauptrasen_count": svc_resp.get("service_response", {}).get("count"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
