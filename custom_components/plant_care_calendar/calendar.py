"""Calendar platform exposing planned care tasks and seasonal windows."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import PlantCareCoordinator
from .models import CareTask
from .scheduler import compute_all_tasks


def _task_to_calendar_event(task: CareTask) -> CalendarEvent:
    desc_parts = []
    if task.product:
        desc_parts.append(f"Produkt: {task.product}")
    if task.calculated_amount:
        desc_parts.append(f"Bedarf: {task.calculated_amount}")
    if task.notes:
        desc_parts.append(task.notes)
    if task.weather_hint:
        desc_parts.append(f"Hinweis: {task.weather_hint}")

    return CalendarEvent(
        start=task.window_start,
        end=task.window_end + timedelta(days=1),
        summary=task.summary,
        description="\n".join(desc_parts) if desc_parts else None,
        location=task.area_name,
        uid=task.task_id,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Plant Care Calendar entity."""
    coordinator: PlantCareCoordinator = hass.data[DOMAIN]["entries"][entry.entry_id]
    async_add_entities([PlantCareCalendarEntity(coordinator, entry)])


class PlantCareCalendarEntity(CoordinatorEntity[PlantCareCoordinator], CalendarEntity):
    """Native Home Assistant calendar entity for all plant & lawn care tasks."""

    _attr_has_entity_name = True
    _attr_name = "Pflanzenpflege"
    _attr_icon = "mdi:calendar-month"

    def __init__(self, coordinator: PlantCareCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_calendar"
        self.entity_id = "calendar.pflanzenpflege"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Plant Care Calendar",
            model="Pflegeplaner",
        )

    @property
    def event(self) -> CalendarEvent | None:
        """Return the current or next upcoming calendar event."""
        today = dt_util.now().date()
        active = [t for t in self.coordinator.tasks if t.window_end >= today]
        if not active:
            return None
        return _task_to_calendar_event(active[0])

    async def async_get_events(
        self,
        hass: HomeAssistant,
        start_date: datetime,
        end_date: datetime,
    ) -> list[CalendarEvent]:
        """Return calendar events within the requested range, extending dynamically across multiple years."""
        range_start = start_date.date()
        range_end = end_date.date()
        today = dt_util.now().date()
        needed_days = (range_end - today).days + 31

        if needed_days > self.coordinator.horizon_days:
            tasks = compute_all_tasks(
                self.coordinator.storage.plants,
                self.coordinator.storage.areas,
                self.coordinator.storage.history,
                today,
                horizon_days=min(3650, needed_days),
                temp_c=self.coordinator.temp_c,
                weather_state=self.coordinator.weather_state,
                language=self.coordinator.language,
            )
        else:
            tasks = self.coordinator.tasks

        events: list[CalendarEvent] = []
        for task in tasks:
            # All-day event [window_start, window_end + 1d) intersects [range_start, range_end]
            if task.window_end >= range_start and task.window_start <= range_end:
                events.append(_task_to_calendar_event(task))
        return events
