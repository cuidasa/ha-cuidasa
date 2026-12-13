"""Sensores → Cuidasa (HA3, docs/SPEC-homeassistant.md §4.6).

O usuário escolhe nas opções quais sensores de fuga, fumo, CO e gás abrem problema e quais só registram no
histórico do cômodo (padrão: nenhum). Só a transição real `off → on` vira evento: `unknown`/`unavailable → on`
(reinício do HA, sensor que volta à rede) não conta. Ao Cuidasa vão só o tipo, a ação, a hora e refs opacos (HMAC com
o sal da casa): nunca o entity_id, o area_id nem o nome do sensor. Nenhum caminho daqui chama o diagnóstico; o
problema nasce sem análise.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util

from .api import (
    CuidasaApiError,
    CuidasaAuthError,
    CuidasaClient,
    CuidasaConnectionError,
    CuidasaError,
    room_ref,
    sensor_ref,
)
from .const import ACTION_LOG, ACTION_OPEN_PROBLEM, CONF_SENSORS_LOG, CONF_SENSORS_PROBLEM, SENSOR_KINDS

_LOGGER = logging.getLogger(__name__)
# segundos até cada nova tentativa, só para rede e 5xx (o `event_id` torna a repetição segura no servidor)
RETRY_DELAYS = (30, 120)
# sensor que pisca (off ↔ on em loop): no máximo um envio por minuto por sensor; o servidor ainda soma em 6 h
MIN_INTERVAL = timedelta(seconds=60)


def sensor_actions(options: dict[str, Any]) -> dict[str, str]:
    """entity_id → ação escolhida nas opções. «Abrir problema» vence se o mesmo sensor estiver nas duas listas."""
    actions = {entity_id: ACTION_LOG for entity_id in options.get(CONF_SENSORS_LOG, [])}
    actions.update({entity_id: ACTION_OPEN_PROBLEM for entity_id in options.get(CONF_SENSORS_PROBLEM, [])})
    return actions


def _kind(hass: HomeAssistant, entity_id: str, attributes: dict[str, Any]) -> str | None:
    entry = er.async_get(hass).async_get(entity_id)
    device_class = (entry and (entry.device_class or entry.original_device_class)) or attributes.get("device_class")
    return SENSOR_KINDS.get(str(device_class)) if device_class else None


def _area_id(hass: HomeAssistant, entity_id: str) -> str | None:
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None:
        return None
    if entry.area_id:
        return entry.area_id
    if entry.device_id and (device := dr.async_get(hass).async_get(entry.device_id)):
        return device.area_id
    return None


def build_event(
    hass: HomeAssistant, ref_salt: str, entity_id: str, action: str, changed_at: datetime, attributes: dict[str, Any]
) -> dict[str, Any] | None:
    """Corpo do POST /v1/events, ou None se o sensor não é de um tipo que o Cuidasa conhece."""
    kind = _kind(hass, entity_id, attributes)
    if kind is None:
        return None
    body: dict[str, Any] = {
        # chave da intenção: estável entre retentativas (a hora é a da transição, em UTC)
        "event_id": f"{sensor_ref(ref_salt, entity_id)}:{dt_util.as_utc(changed_at).isoformat()}",
        "kind": kind,
        "action": action,
        # hora local do HA: o offset diz ao Cuidasa o relógio da casa («detectou água às 14:02»)
        "occurred_at": dt_util.as_local(changed_at).isoformat(),
    }
    if area_id := _area_id(hass, entity_id):
        body["room_ref"] = room_ref(ref_salt, area_id)
    return body


class SensorEvents:
    """Escuta os sensores escolhidos e envia cada disparo `off → on` ao Cuidasa."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: CuidasaClient, ref_salt: str) -> None:
        self._hass = hass
        self._entry = entry
        self._client = client
        self._ref_salt = ref_salt
        self._actions = sensor_actions(dict(entry.options))
        self._last_sent: dict[str, datetime] = {}

    @callback
    def async_start(self) -> Callable[[], None] | None:
        if not self._actions:
            return None
        return async_track_state_change_event(self._hass, list(self._actions), self._on_change)

    @callback
    def _on_change(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if old is None or new is None or old.state != STATE_OFF or new.state != STATE_ON:
            return
        entity_id = event.data["entity_id"]
        last = self._last_sent.get(entity_id)
        if last is not None and new.last_changed - last < MIN_INTERVAL:
            return
        self._last_sent[entity_id] = new.last_changed
        body = build_event(
            self._hass, self._ref_salt, entity_id, self._actions[entity_id], new.last_changed, dict(new.attributes)
        )
        if body is None:
            _LOGGER.warning("Cuidasa: %s is not a leak, smoke, CO or gas sensor; event not sent", entity_id)
            return
        self._entry.async_create_background_task(self._hass, self._send(body, 0), "cuidasa_sensor_event")

    async def _send(self, body: dict[str, Any], attempt: int) -> None:
        try:
            result = await self._client.post_event(body)
        except CuidasaAuthError:
            self._entry.async_start_reauth(self._hass)
            return
        except CuidasaApiError as err:
            if err.status is not None and err.status >= 500 and attempt < len(RETRY_DELAYS):
                self._retry(body, attempt)
                return
            # 4xx (validação, teto diário, casa não definida): repetir não muda nada
            _LOGGER.warning("Cuidasa did not record the sensor event (%s)", err)
            return
        except CuidasaConnectionError as err:
            if attempt < len(RETRY_DELAYS):
                self._retry(body, attempt)
            else:
                _LOGGER.warning("Cuidasa unreachable; sensor event not recorded (%s)", err)
            return
        except CuidasaError as err:
            # Termos desatualizados (403) ou integração antiga (426): o tempo não resolve; a conferência avisa
            _LOGGER.warning("Cuidasa did not record the sensor event (%s)", err)
            return
        if isinstance(result, dict) and result.get("problem_skipped") == "ROOM_NOT_LINKED":
            _LOGGER.warning(
                "Cuidasa: the sensor's area is not linked to a room; the event was recorded for the house only"
            )

    def _retry(self, body: dict[str, Any], attempt: int) -> None:
        @callback
        def _again(_now: datetime) -> None:
            self._entry.async_create_background_task(self._hass, self._send(body, attempt + 1), "cuidasa_sensor_event")

        self._entry.async_on_unload(async_call_later(self._hass, RETRY_DELAYS[attempt], _again))
