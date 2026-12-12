"""Sensor platform providing global summary sensors and optional per-plant devices."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, OPEN_STATUSES, STATUS_DUE, STATUS_OVERDUE
from .coordinator import PlantCareCoordinator
from .models import Plant


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up global sensors and per-plant sensors (if enabled)."""
    coordinator: PlantCareCoordinator = hass.data[DOMAIN]["entries"][entry.entry_id]
    entities: list[SensorEntity] = [
        GlobalDueCountSensor(coordinator, entry),
        GlobalOverdueCountSensor(coordinator, entry),
        GlobalNextTaskSensor(coordinator, entry),
    ]

    known_plant_ids: set[str] = set()
    if coordinator.per_plant_devices:
        for plant in coordinator.storage.plants:
            known_plant_ids.add(plant.plant_id)
            entities.extend(
                [
                    PlantNextTaskSensor(coordinator, entry, plant.plant_id),
                    PlantDueCountSensor(coordinator, entry, plant.plant_id),
                ]
            )

    async_add_entities(entities)

    @callback
    def _on_plants_updated(plants: list[Plant]) -> None:
        if not coordinator.per_plant_devices:
            return
        new_entities: list[SensorEntity] = []
        for plant in plants:
            if plant.plant_id not in known_plant_ids:
                known_plant_ids.add(plant.plant_id)
                new_entities.extend(
                    [
                        PlantNextTaskSensor(coordinator, entry, plant.plant_id),
                        PlantDueCountSensor(coordinator, entry, plant.plant_id),
                    ]
                )
        if new_entities:
            async_add_entities(new_entities)

    coordinator.register_plant_listener(_on_plants_updated)


class _BaseGlobalSensor(CoordinatorEntity[PlantCareCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: PlantCareCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Plant Care Calendar",
            model="Pflegeplaner",
        )


class GlobalDueCountSensor(_BaseGlobalSensor):
    """Count of currently due + overdue care tasks."""

    _attr_name = "Fällige Aufgaben"
    _attr_icon = "mdi:calendar-alert"

    def __init__(self, coordinator: PlantCareCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_due_tasks"
        self.entity_id = "sensor.pflanzenpflege_faellige_aufgaben"

    @property
    def native_value(self) -> int:
        return sum(
            1
            for t in self.coordinator.open_tasks
            if t.status in (STATUS_DUE, STATUS_OVERDUE)
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "upcoming_count": len(self.coordinator.open_tasks),
            "weather_hint": self.coordinator.weather_banner,
            "tasks": [
                t.to_dict()
                for t in self.coordinator.open_tasks
                if t.status in (STATUS_DUE, STATUS_OVERDUE)
            ],
        }


class GlobalOverdueCountSensor(_BaseGlobalSensor):
    """Count of overdue care tasks."""

    _attr_name = "Überfällige Aufgaben"
    _attr_icon = "mdi:alert-circle-outline"

    def __init__(self, coordinator: PlantCareCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_overdue_tasks"
        self.entity_id = "sensor.pflanzenpflege_ueberfaellige_aufgaben"

    @property
    def native_value(self) -> int:
        return sum(1 for t in self.coordinator.open_tasks if t.status == STATUS_OVERDUE)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "tasks": [
                t.to_dict()
                for t in self.coordinator.open_tasks
                if t.status == STATUS_OVERDUE
            ]
        }


class GlobalNextTaskSensor(_BaseGlobalSensor):
    """Next scheduled or open care task across all plants."""

    _attr_name = "Nächste Aufgabe"
    _attr_icon = "mdi:sprout"

    def __init__(self, coordinator: PlantCareCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_next_task"
        self.entity_id = "sensor.pflanzenpflege_naechste_aufgabe"

    @property
    def native_value(self) -> str:
        tasks = self.coordinator.tasks
        if not tasks:
            return "Keine geplanten Aufgaben"
        return tasks[0].summary

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        tasks = self.coordinator.tasks
        if not tasks:
            return {"weather_hint": self.coordinator.weather_banner}
        first = tasks[0]
        return {
            "task_id": first.task_id,
            "plant_id": first.plant_id,
            "plant_name": first.plant_name,
            "area_name": first.area_name,
            "care_type": first.care_type,
            "status": first.status,
            "due_date": first.due_date.isoformat(),
            "days_until_due": first.days_until_due,
            "product": first.product,
            "calculated_amount": first.calculated_amount,
            "weather_hint": first.weather_hint or self.coordinator.weather_banner,
        }


class _BasePlantSensor(CoordinatorEntity[PlantCareCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: PlantCareCoordinator,
        entry: ConfigEntry,
        plant_id: str,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._plant_id = plant_id

    @property
    def _plant(self) -> Plant | None:
        return self.coordinator.get_plant(self._plant_id)

    @property
    def available(self) -> bool:
        return super().available and self._plant is not None

    @property
    def device_info(self) -> DeviceInfo:
        plant = self._plant
        name = plant.name if plant else self._plant_id
        return DeviceInfo(
            identifiers={(DOMAIN, f"plant_{self._plant_id}")},
            name=name,
            manufacturer="Plant Care Calendar",
            model=plant.plant_type if plant else "plant",
            suggested_area=self.coordinator.get_area_name(plant.area_id) if plant else None,
            via_device=(DOMAIN, self._entry.entry_id),
        )


class PlantNextTaskSensor(_BasePlantSensor):
    """Per-plant next task sensor with full task details in attributes."""

    _attr_name = "Nächste Aufgabe"
    _attr_icon = "mdi:calendar-check"

    def __init__(
        self,
        coordinator: PlantCareCoordinator,
        entry: ConfigEntry,
        plant_id: str,
    ) -> None:
        super().__init__(coordinator, entry, plant_id)
        self._attr_unique_id = f"{entry.entry_id}_plant_{plant_id}_next_task"
        self.entity_id = f"sensor.{plant_id}_naechste_aufgabe"

    @property
    def native_value(self) -> str:
        plant_tasks = [t for t in self.coordinator.tasks if t.plant_id == self._plant_id]
        if not plant_tasks:
            return "Keine geplanten Aufgaben"
        return plant_tasks[0].title

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        plant = self._plant
        plant_tasks = [t for t in self.coordinator.tasks if t.plant_id == self._plant_id]
        attrs: dict[str, Any] = {
            "plant_id": self._plant_id,
            "area_name": self.coordinator.get_area_name(plant.area_id) if plant else "",
            "area_sqm": plant.area_sqm if plant else None,
            "upcoming_tasks": [t.to_dict() for t in plant_tasks[:12]],
        }
        if plant_tasks:
            first = plant_tasks[0]
            attrs.update(
                {
                    "task_id": first.task_id,
                    "care_type": first.care_type,
                    "status": first.status,
                    "due_date": first.due_date.isoformat(),
                    "days_until_due": first.days_until_due,
                    "product": first.product,
                    "calculated_amount": first.calculated_amount,
                    "notes": first.notes,
                    "weather_hint": first.weather_hint,
                }
            )
        return attrs


class PlantDueCountSensor(_BasePlantSensor):
    """Per-plant count of due/overdue tasks."""

    _attr_name = "Fällige Aufgaben"
    _attr_icon = "mdi:clipboard-check-outline"

    def __init__(
        self,
        coordinator: PlantCareCoordinator,
        entry: ConfigEntry,
        plant_id: str,
    ) -> None:
        super().__init__(coordinator, entry, plant_id)
        self._attr_unique_id = f"{entry.entry_id}_plant_{plant_id}_due_count"
        self.entity_id = f"sensor.{plant_id}_faellige_aufgaben"

    @property
    def native_value(self) -> int:
        return sum(
            1
            for t in self.coordinator.open_tasks
            if t.plant_id == self._plant_id and t.status in (STATUS_DUE, STATUS_OVERDUE)
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        due_tasks = [
            t.to_dict()
            for t in self.coordinator.open_tasks
            if t.plant_id == self._plant_id and t.status in OPEN_STATUSES
        ]
        return {"due_tasks": due_tasks}
