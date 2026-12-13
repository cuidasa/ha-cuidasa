"""Integração Cuidasa para o Home Assistant, v0.4 (HA1b, HA2, HA3 e HA4, docs/SPEC-homeassistant.md).

A entrada guarda o token da ligação (uma casa) e confere a ligação a cada 6 h: 401 abre o reauth (ligação revogada no
app ou por troca de senha); 403 TERMS_OUTDATED vira um aviso de reparo, sem reauth e sem apagar nada. Remover a
integração desliga a ligação no Cuidasa (DELETE /v1/connection, melhor esforço). Se o usuário escolheu nas opções o
que vem do Cuidasa (resumo, tarefas; padrão: nada), um coordinator lê GET /v1/summary a cada 30 min para os sensores e
o to-do (HA4). Os sensores escolhidos nas opções (padrão: nenhum) mandam cada disparo `off → on` ao Cuidasa (HA3).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from .api import CuidasaAuthError, CuidasaClient, CuidasaClientOutdated, CuidasaError, CuidasaTermsOutdated
from .const import CONF_FROM_CUIDASA, CONF_TOKEN, DOMAIN, FROM_SUMMARY, FROM_TASKS, ISSUE_TERMS_OUTDATED
from .coordinator import CuidasaSummaryCoordinator
from .events import SensorEvents

_LOGGER = logging.getLogger(__name__)
CHECK_INTERVAL = timedelta(hours=6)
PLATFORMS = [Platform.SENSOR, Platform.TODO]


@dataclass
class CuidasaData:
    """O cliente da ligação e, só quando algo vem do Cuidasa (opções), o coordinator do resumo."""

    client: CuidasaClient
    coordinator: CuidasaSummaryCoordinator | None = None


type CuidasaConfigEntry = ConfigEntry[CuidasaData]


def _client(hass: HomeAssistant, entry: ConfigEntry) -> CuidasaClient:
    return CuidasaClient(async_get_clientsession(hass), entry.data[CONF_TOKEN], HA_VERSION)


def _set_terms_issue(hass: HomeAssistant, entry: ConfigEntry, active: bool) -> None:
    issue_id = f"{ISSUE_TERMS_OUTDATED}_{entry.entry_id}"
    if not active:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_TERMS_OUTDATED,
        translation_placeholders={"house": entry.title},
        learn_more_url="https://cuidasa.app",
    )


# chave da entidade (fim do unique_id) → opção que a cria
_ENTITY_OPTION = {
    "open_problems": FROM_SUMMARY,
    "overdue_tasks": FROM_SUMMARY,
    "next_task": FROM_SUMMARY,
    "plan": FROM_TASKS,
}


def _drop_unwanted_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Opção desmarcada tira a entidade do registro, em vez de deixá-la «indisponível» para sempre.

    Só as entidades desta tabela: as de outras fatias (sensores do HA3, por exemplo) não dependem desta opção.
    """
    wanted = set(entry.options.get(CONF_FROM_CUIDASA, []))
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        key = item.unique_id.removeprefix(f"{entry.unique_id}_")
        if key in _ENTITY_OPTION and _ENTITY_OPTION[key] not in wanted:
            registry.async_remove(item.entity_id)


async def async_setup_entry(hass: HomeAssistant, entry: CuidasaConfigEntry) -> bool:
    client = _client(hass, entry)
    ref_salt: str | None = None
    try:
        ref_salt = (await client.get_connection()).get("ref_salt")
    except CuidasaAuthError:
        raise ConfigEntryAuthFailed("Cuidasa connection revoked or expired") from None
    except CuidasaTermsOutdated:
        _set_terms_issue(hass, entry, True)
    except CuidasaClientOutdated:
        raise ConfigEntryError("Update the Cuidasa integration") from None
    except CuidasaError as err:
        raise ConfigEntryNotReady(f"Cuidasa unavailable ({err})") from None
    else:
        _set_terms_issue(hass, entry, False)
    _drop_unwanted_entities(hass, entry)
    coordinator = None
    if entry.options.get(CONF_FROM_CUIDASA):
        coordinator = CuidasaSummaryCoordinator(hass, entry, client)
        # sem first_refresh que falha a entrada: um erro passageiro deixa as entidades indisponíveis até a próxima
        # leitura, e o 401 abre o reauth pelo próprio coordinator
        await coordinator.async_refresh()
    entry.runtime_data = CuidasaData(client, coordinator)
    if coordinator is not None:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # sem o sal (Termos desatualizados na leitura da ligação) os eventos esperam o próximo carregamento da entrada
    if ref_salt and (stop := SensorEvents(hass, entry, client, ref_salt).async_start()):
        entry.async_on_unload(stop)

    async def _check(_now: datetime) -> None:
        try:
            await client.get_connection()
        except CuidasaAuthError:
            entry.async_start_reauth(hass)
        except CuidasaTermsOutdated:
            _set_terms_issue(hass, entry, True)
        except CuidasaError as err:
            _LOGGER.debug("Cuidasa connection check failed (%s)", err)
        else:
            _set_terms_issue(hass, entry, False)
            if ref_salt is None:
                # carregou com os Termos pendentes: sem o sal os sensores não são escutados
                hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(async_track_time_interval(hass, _check, CHECK_INTERVAL))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CuidasaConfigEntry) -> bool:
    if entry.runtime_data.coordinator is None:
        return True
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remover a integração desliga a ligação no Cuidasa. Se a chamada falhar, o app mostra «último uso há N dias»."""
    _set_terms_issue(hass, entry, False)
    try:
        await _client(hass, entry).disconnect()
    except CuidasaError as err:
        _LOGGER.warning("Could not disconnect from Cuidasa (%s); disconnect it in the Cuidasa app", err)
