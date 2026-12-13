"""Base das entidades que vêm do Cuidasa (HA4): um dispositivo de serviço por casa ligada."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CuidasaSummaryCoordinator


class CuidasaEntity(CoordinatorEntity[CuidasaSummaryCoordinator]):
    """Entidade de uma casa ligada. O `unique_id` é o id da casa no Cuidasa + a chave (a entrada é por casa)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: CuidasaSummaryCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.unique_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(entry.unique_id))},
            name=entry.title,
            manufacturer="Cuidasa",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://cuidasa.app",
        )
