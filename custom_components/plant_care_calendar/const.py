"""Constants for the Plant Care Calendar integration."""

from __future__ import annotations

DOMAIN = "plant_care_calendar"
STORAGE_VERSION = 1

PANEL_FRONTEND_URL = "plant-care-calendar"
PANEL_TITLE = "Pflanzenpflege"
PANEL_ICON = "mdi:sprout"
PANEL_STATIC_DIR = "/plant_care_calendar_static"
PANEL_URL = f"{PANEL_STATIC_DIR}/plant-care-panel.js"

# Config / Option keys
CONF_TITLE = "title"
CONF_LANGUAGE = "language"
CONF_PER_PLANT_DEVICES = "per_plant_devices"
CONF_DEFAULT_LEAD_DAYS = "default_lead_days"
CONF_WEATHER_ENTITY = "weather_entity"
CONF_TEMPERATURE_ENTITY = "temperature_entity"
CONF_CALENDAR_HORIZON_YEARS = "calendar_horizon_years"
CONF_PERENUAL_API_KEY = "perenual_api_key"
CONF_OPENPLANTBOOK_CLIENT_ID = "openplantbook_client_id"
CONF_OPENPLANTBOOK_CLIENT_SECRET = "openplantbook_client_secret"
CONF_OPENROUTER_API_KEY = "openrouter_api_key"
CONF_OPENROUTER_MODEL = "openrouter_model"
CONF_CLIMATE_REGION = "climate_region"

DEFAULT_TITLE = "Pflanzenpflege"
DEFAULT_LANGUAGE = "de"
DEFAULT_PER_PLANT_DEVICES = True
DEFAULT_LEAD_DAYS = 7
DEFAULT_CALENDAR_HORIZON_YEARS = 3
DEFAULT_OPENROUTER_MODEL = "google/gemini-2.5-flash"
DEFAULT_CLIMATE_REGION = "Mitteleuropa (DACH)"

# Plant types
PLANT_TYPES = (
    "lawn",
    "hedge",
    "tree",
    "shrub",
    "perennial",
    "vegetable",
    "houseplant",
    "custom",
)

# Care types
CARE_TYPES = (
    "fertilize",
    "prune",
    "scarify",
    "topdress_sand",
    "lime",
    "water",
    "repot",
    "overseed",
    "protect",
    "custom",
)

# Schedule modes
SCHEDULE_SEASONAL = "seasonal_windows"
SCHEDULE_INTERVAL = "interval"
SCHEDULE_MODES = (SCHEDULE_SEASONAL, SCHEDULE_INTERVAL)

WINDOW_DISPLAY_SPAN = "span"
WINDOW_DISPLAY_TARGET_DAY = "target_day"

# Task statuses
STATUS_SCHEDULED = "scheduled"
STATUS_UPCOMING = "upcoming"
STATUS_DUE = "due"
STATUS_OVERDUE = "overdue"
STATUS_COMPLETED = "completed"
STATUS_SKIPPED = "skipped"

OPEN_STATUSES = (STATUS_OVERDUE, STATUS_DUE, STATUS_UPCOMING)

# History actions
ACTION_COMPLETED = "completed"
ACTION_SKIPPED = "skipped"

# Services
SERVICE_GET_TASKS = "get_tasks"
SERVICE_COMPLETE_TASK = "complete_task"
SERVICE_SKIP_TASK = "skip_task"
