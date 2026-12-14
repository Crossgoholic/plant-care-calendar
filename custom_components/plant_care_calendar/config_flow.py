"""Config and Options Flow for Plant Care Calendar."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_CALENDAR_HORIZON_YEARS,
    CONF_CLIMATE_REGION,
    CONF_DEFAULT_LEAD_DAYS,
    CONF_LANGUAGE,
    CONF_OPENPLANTBOOK_CLIENT_ID,
    CONF_OPENPLANTBOOK_CLIENT_SECRET,
    CONF_OPENROUTER_API_KEY,
    CONF_OPENROUTER_MODEL,
    CONF_PERENUAL_API_KEY,
    CONF_PER_PLANT_DEVICES,
    CONF_TEMPERATURE_ENTITY,
    CONF_TITLE,
    CONF_WEATHER_ENTITY,
    DEFAULT_CALENDAR_HORIZON_YEARS,
    DEFAULT_CLIMATE_REGION,
    DEFAULT_LANGUAGE,
    DEFAULT_LEAD_DAYS,
    DEFAULT_OPENROUTER_MODEL,
    DEFAULT_PER_PLANT_DEVICES,
    DEFAULT_TITLE,
    DOMAIN,
)


def _build_schema(defaults: dict[str, Any], *, include_title: bool) -> vol.Schema:
    fields: dict[Any, Any] = {}
    if include_title:
        fields[vol.Required(CONF_TITLE, default=defaults.get(CONF_TITLE, DEFAULT_TITLE))] = selector.TextSelector()
    fields[
        vol.Required(CONF_LANGUAGE, default=defaults.get(CONF_LANGUAGE, DEFAULT_LANGUAGE))
    ] = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                {"value": "de", "label": "Deutsch"},
                {"value": "en", "label": "English"},
            ],
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )
    fields[
        vol.Required(
            CONF_PER_PLANT_DEVICES,
            default=defaults.get(CONF_PER_PLANT_DEVICES, DEFAULT_PER_PLANT_DEVICES),
        )
    ] = selector.BooleanSelector()
    fields[
        vol.Required(
            CONF_DEFAULT_LEAD_DAYS,
            default=defaults.get(CONF_DEFAULT_LEAD_DAYS, DEFAULT_LEAD_DAYS),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=0, max=60, step=1, mode=selector.NumberSelectorMode.BOX)
    )
    fields[
        vol.Required(
            CONF_CALENDAR_HORIZON_YEARS,
            default=defaults.get(CONF_CALENDAR_HORIZON_YEARS, DEFAULT_CALENDAR_HORIZON_YEARS),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=1, max=10, step=1, mode=selector.NumberSelectorMode.BOX)
    )

    weather_default = defaults.get(CONF_WEATHER_ENTITY)
    if weather_default:
        fields[vol.Optional(CONF_WEATHER_ENTITY, default=weather_default)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="weather")
        )
    else:
        fields[vol.Optional(CONF_WEATHER_ENTITY)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="weather")
        )

    temp_default = defaults.get(CONF_TEMPERATURE_ENTITY)
    if temp_default:
        fields[vol.Optional(CONF_TEMPERATURE_ENTITY, default=temp_default)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
        )
    else:
        fields[vol.Optional(CONF_TEMPERATURE_ENTITY)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
        )

    fields[
        vol.Optional(CONF_PERENUAL_API_KEY, default=defaults.get(CONF_PERENUAL_API_KEY, ""))
    ] = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
    fields[
        vol.Optional(CONF_OPENPLANTBOOK_CLIENT_ID, default=defaults.get(CONF_OPENPLANTBOOK_CLIENT_ID, ""))
    ] = selector.TextSelector()
    fields[
        vol.Optional(CONF_OPENPLANTBOOK_CLIENT_SECRET, default=defaults.get(CONF_OPENPLANTBOOK_CLIENT_SECRET, ""))
    ] = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
    fields[
        vol.Optional(CONF_OPENROUTER_API_KEY, default=defaults.get(CONF_OPENROUTER_API_KEY, ""))
    ] = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
    fields[
        vol.Optional(CONF_OPENROUTER_MODEL, default=defaults.get(CONF_OPENROUTER_MODEL, DEFAULT_OPENROUTER_MODEL))
    ] = selector.TextSelector()
    fields[
        vol.Optional(CONF_CLIMATE_REGION, default=defaults.get(CONF_CLIMATE_REGION, DEFAULT_CLIMATE_REGION))
    ] = selector.TextSelector()

    return vol.Schema(fields)


class PlantCareCalendarConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Plant Care Calendar."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle the initial setup step."""
        if user_input is not None:
            await self.async_set_unique_id(DOMAIN)
            self._abort_if_unique_id_configured()
            title = str(user_input.get(CONF_TITLE) or DEFAULT_TITLE).strip()
            return self.async_create_entry(title=title, data=user_input)

        return self.async_show_form(
            step_id="user",
            data_schema=_build_schema({}, include_title=True),
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> PlantCareCalendarOptionsFlow:
        return PlantCareCalendarOptionsFlow(config_entry)


class PlantCareCalendarOptionsFlow(config_entries.OptionsFlow):
    """Handle integration options updates."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Manage integration options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        merged = {**self._config_entry.data, **self._config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=_build_schema(merged, include_title=False),
        )
