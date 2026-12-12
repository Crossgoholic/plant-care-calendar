"""Plant Care Calendar Home Assistant custom integration."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import panel_custom
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

try:
    from homeassistant.components.http import StaticPathConfig
except ImportError:  # Home Assistant < 2024.7
    StaticPathConfig = None  # type: ignore[assignment,misc]

from .const import (
    CONF_LANGUAGE,
    DEFAULT_LANGUAGE,
    DOMAIN,
    PANEL_FRONTEND_URL,
    PANEL_ICON,
    PANEL_STATIC_DIR,
    PANEL_TITLE,
    PANEL_URL,
)
from .coordinator import PlantCareCoordinator, merged_entry_config
from .services import async_register_services
from .storage import PlantCareStorage
from .templates_loader import load_builtin_templates
from .websocket_api import async_register_websocket_commands

PLATFORMS: list[Platform] = [Platform.CALENDAR, Platform.TODO, Platform.SENSOR]


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Register static frontend asset and sidebar custom panel once."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("panel_registered"):
        return

    frontend_dir = Path(__file__).parent / "frontend"
    if StaticPathConfig is not None and hasattr(hass.http, "async_register_static_paths"):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(PANEL_STATIC_DIR, str(frontend_dir), cache_headers=False)]
        )
    else:
        hass.http.register_static_path(PANEL_STATIC_DIR, str(frontend_dir), False)

    if PANEL_FRONTEND_URL not in hass.data.get("frontend_panels", {}):
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=PANEL_FRONTEND_URL,
            webcomponent_name="plant-care-panel",
            sidebar_title=PANEL_TITLE,
            sidebar_icon=PANEL_ICON,
            module_url=PANEL_URL,
            require_admin=False,
        )
    domain_data["panel_registered"] = True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Plant Care Calendar from a config entry."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    entries = domain_data.setdefault("entries", {})

    cfg = merged_entry_config(entry)
    language = str(cfg.get(CONF_LANGUAGE, DEFAULT_LANGUAGE))
    await hass.async_add_executor_job(load_builtin_templates, language)
    storage = PlantCareStorage(hass, entry.entry_id, language=language)
    await storage.async_load()

    coordinator = PlantCareCoordinator(hass, entry, storage)
    entries[entry.entry_id] = coordinator

    await _async_register_frontend(hass)
    async_register_websocket_commands(hass)
    async_register_services(hass)

    await coordinator.async_config_entry_first_refresh()
    coordinator.async_setup_listeners()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    entries: dict[str, PlantCareCoordinator] = hass.data.get(DOMAIN, {}).get("entries", {})
    coord = entries.get(entry.entry_id)
    if coord:
        coord.async_teardown_listeners()
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        entries.pop(entry.entry_id, None)
    return unload_ok
