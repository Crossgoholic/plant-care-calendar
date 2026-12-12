"""ToDo platform synchronizing due and upcoming plant care tasks."""

from __future__ import annotations

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, STATUS_OVERDUE
from .coordinator import PlantCareCoordinator
from .models import CareTask


def _task_to_todo_item(task: CareTask) -> TodoItem:
    summary = task.summary
    if task.status == STATUS_OVERDUE:
        summary = f"[Überfällig] {summary}"

    desc_parts = []
    if task.product:
        desc_parts.append(f"Produkt: {task.product}")
    if task.calculated_amount:
        desc_parts.append(f"Menge: {task.calculated_amount}")
    if task.notes:
        desc_parts.append(task.notes)
    if task.weather_hint:
        desc_parts.append(f"⚠️ {task.weather_hint}")

    return TodoItem(
        uid=task.task_id,
        summary=summary,
        status=TodoItemStatus.NEEDS_ACTION,
        due=task.due_date,
        description="\n".join(desc_parts) if desc_parts else None,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Plant Care ToDo list entity."""
    coordinator: PlantCareCoordinator = hass.data[DOMAIN]["entries"][entry.entry_id]
    async_add_entities([PlantCareTodoListEntity(coordinator, entry)])


class PlantCareTodoListEntity(CoordinatorEntity[PlantCareCoordinator], TodoListEntity):
    """Bidirectionally synced ToDo list for due & upcoming plant care tasks."""

    _attr_has_entity_name = True
    _attr_name = "Pflanzenpflege"
    _attr_icon = "mdi:format-list-checks"
    _attr_supported_features = (
        TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
    )

    def __init__(self, coordinator: PlantCareCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_todo"
        self.entity_id = "todo.pflanzenpflege"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Plant Care Calendar",
            model="Pflegeplaner",
        )

    @property
    def todo_items(self) -> list[TodoItem]:
        """Return currently due, overdue, and upcoming tasks."""
        return [_task_to_todo_item(t) for t in self.coordinator.open_tasks]

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Handle completing a ToDo item by logging completion and rescheduling."""
        if item.uid and item.status == TodoItemStatus.COMPLETED:
            await self.coordinator.async_complete_task(task_id=item.uid)

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Handle deleting ToDo items as deliberate skip of the current cycle."""
        for uid in uids:
            await self.coordinator.async_skip_task(
                task_id=uid,
                note="Über ToDo-Liste übersprungen",
            )
