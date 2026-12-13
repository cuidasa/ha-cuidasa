"""Leitura periódica do que vem do Cuidasa (HA4, docs/SPEC-homeassistant.md §7): GET /v1/summary a cada 30 min.

Só existe quando o usuário escolheu resumo ou tarefas nas opções. O Cuidasa nunca chama o HA: a integração consulta.
401 abre o reauth (pelo próprio coordinator); 403 TERMS_OUTDATED e erros passageiros deixam as entidades indisponíveis
até a próxima leitura, sem reauth e sem apagar nada (o aviso de reparo é da checagem de 6 h em __init__.py).
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import CuidasaAuthError, CuidasaClient, CuidasaError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
SUMMARY_INTERVAL = timedelta(minutes=30)


class CuidasaSummaryCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Contagens e tarefas do plano da casa ligada."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: CuidasaClient) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=SUMMARY_INTERVAL)
        self._client = client

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self._client.get_summary()
        except CuidasaAuthError:
            raise ConfigEntryAuthFailed("Cuidasa connection revoked or expired") from None
        except CuidasaError as err:
            # só status e código, nunca o token
            raise UpdateFailed(f"Cuidasa unavailable ({err})") from None
        # 200 que não é o objeto do contrato (portal cativo, proxy): indisponível, não erro em cada entidade
        if not isinstance(data, dict):
            raise UpdateFailed("Cuidasa unavailable (bad body)")
        return data
