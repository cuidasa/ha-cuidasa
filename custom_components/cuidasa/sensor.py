"""Sensores de resumo (HA4, docs/SPEC-homeassistant.md §7): problemas abertos, tarefas vencidas e a próxima tarefa."""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CuidasaConfigEntry
from .const import CONF_FROM_CUIDASA, FROM_SUMMARY
from .entity import CuidasaEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: CuidasaConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data.coordinator
    if coordinator is None or FROM_SUMMARY not in entry.options.get(CONF_FROM_CUIDASA, []):
        return
    async_add_entities(
        [
            CuidasaCountSensor(coordinator, "open_problems"),
            CuidasaCountSensor(coordinator, "overdue_tasks"),
            CuidasaNextTaskSensor(coordinator, "next_task"),
        ]
    )


class CuidasaCountSensor(CuidasaEntity, SensorEntity):
    """Contagem vinda do resumo (`open_problems`, `overdue_tasks`)."""

    @property
    def native_value(self) -> int | None:
        value = self.coordinator.data.get(self._attr_translation_key or "")
        return value if isinstance(value, int) else None


class CuidasaNextTaskSensor(CuidasaEntity, SensorEntity):
    """Data da próxima tarefa do plano, com o título e o link como atributos. Sem plano ou sem direito, desconhecido."""

    _attr_device_class = SensorDeviceClass.DATE

    def _task(self) -> dict[str, Any] | None:
        task = self.coordinator.data.get("next_task")
        return task if isinstance(task, dict) else None

    @property
    def native_value(self) -> date | None:
        task = self._task()
        try:
            return date.fromisoformat(task["due_on"]) if task else None
        except (KeyError, TypeError, ValueError):
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        task = self._task()
        return {"title": task.get("title"), "url": task.get("url")} if task else None
