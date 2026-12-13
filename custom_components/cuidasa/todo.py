"""Tarefas do plano como lista de to-do, somente leitura (HA4, docs/SPEC-homeassistant.md §7).

Marcar como feita no HA não grava nada no Cuidasa (`plan:complete` só com pedido, §4.2): mostra «Marque no app» e o item
continua na lista. Sem direito ao plano, o servidor devolve um item só, «Renove o plano», sem data.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity, TodoListEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CuidasaConfigEntry
from .const import CONF_FROM_CUIDASA, DOMAIN, FROM_TASKS
from .entity import CuidasaEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: CuidasaConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data.coordinator
    if coordinator is None or FROM_TASKS not in entry.options.get(CONF_FROM_CUIDASA, []):
        return
    async_add_entities([CuidasaPlanTodo(coordinator, "plan")])


def _due(value: Any) -> date | None:
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


class CuidasaPlanTodo(CuidasaEntity, TodoListEntity):
    """As tarefas pendentes do plano da casa ligada, iguais às do app."""

    # a caixa de marcar aparece, mas marcar responde «Marque no app» (§7)
    _attr_supported_features = TodoListEntityFeature.UPDATE_TODO_ITEM

    @property
    def todo_items(self) -> list[TodoItem] | None:
        tasks = self.coordinator.data.get("tasks")
        if not isinstance(tasks, list):
            return None
        return [
            TodoItem(
                uid=str(task["id"]),
                summary=str(task.get("title") or ""),
                status=TodoItemStatus.NEEDS_ACTION,
                due=_due(task.get("due_on")),
                description=task.get("description") or None,
            )
            for task in tasks
            if isinstance(task, dict) and task.get("id")
        ]

    async def async_update_todo_item(self, item: TodoItem) -> None:
        # devolve o estado de antes ao frontend (que pode ter marcado o item na tela) e explica
        self.async_write_ha_state()
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="read_only")
