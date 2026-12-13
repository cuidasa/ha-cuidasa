"""Cliente da API de integrações do Cuidasa, contrato /v1 congelado na HA1a (docs/SPEC-homeassistant.md §4).

O token é a credencial da ligação: vai só no cabeçalho Authorization e nunca entra em mensagem de erro nem em log.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from typing import Any

import aiohttp

from .const import API_URL, VERSION

_TIMEOUT = aiohttp.ClientTimeout(total=20)
_HA_VERSION_CHARS = re.compile(r"[^0-9A-Za-z.+-]")


class CuidasaError(Exception):
    """Erro da API do Cuidasa. A mensagem traz só status e código, nunca o token."""

    def __init__(self, status: int | None = None, code: str | None = None) -> None:
        super().__init__(f"{status} {code}" if status else code or "error")
        self.status = status
        self.code = code


class CuidasaConnectionError(CuidasaError):
    """Rede, DNS ou tempo esgotado."""


class CuidasaApiError(CuidasaError):
    """Resposta de erro da /v1 que não tem tratamento próprio."""


class CuidasaAuthError(CuidasaError):
    """401: token desconhecido, revogado ou expirado. A integração pede reautenticação."""


class CuidasaTermsOutdated(CuidasaError):
    """403 TERMS_OUTDATED (reservado no contrato v1): aviso de reparo, sem reautenticação."""


class CuidasaClientOutdated(CuidasaError):
    """426 CLIENT_OUTDATED: a API não aceita mais esta versão da integração."""


def _ref(prefix: str, ref_salt: str, ha_id: str) -> str:
    digest = hmac.new(bytes.fromhex(ref_salt), ha_id.encode(), hashlib.sha256).digest()
    return f"{prefix}_" + base64.urlsafe_b64encode(digest).decode().rstrip("=")


def room_ref(ref_salt: str, area_id: str) -> str:
    """`r_` + HMAC-SHA256(ref_salt, area_id) em base64url sem `=`. O Cuidasa nunca vê o area_id.

    O ref_salt é da casa (hex de 16 bytes), então reinstalar ou religar com outro token gera os mesmos ref.
    """
    return _ref("r", ref_salt, area_id)


def equipment_ref(ref_salt: str, device_id: str) -> str:
    """`d_` + HMAC-SHA256(ref_salt, device_id): o mesmo desenho do cômodo; o Cuidasa nunca vê o device_id."""
    return _ref("d", ref_salt, device_id)


def sensor_ref(ref_salt: str, entity_id: str) -> str:
    """`s_` + HMAC-SHA256(ref_salt, entity_id): o sensor no `event_id`, sem o Cuidasa ver o entity_id (HA3)."""
    return _ref("s", ref_salt, entity_id)


def user_agent(ha_version: str) -> str:
    """`cuidasa-ha/<versão> HomeAssistant/<versão>`, obrigatório na /v1 para o cliente HA."""
    ha = _HA_VERSION_CHARS.sub("", ha_version)[:32] or "unknown"
    return f"cuidasa-ha/{VERSION} HomeAssistant/{ha}"


class CuidasaClient:
    """Uma ligação (token) = uma casa. Cada método é uma rota da /v1."""

    def __init__(self, session: aiohttp.ClientSession, token: str, ha_version: str, base_url: str = API_URL) -> None:
        self._session = session
        self._headers = {
            "Authorization": f"Bearer {token}",
            "User-Agent": user_agent(ha_version),
            "Accept": "application/json",
        }
        self._base_url = base_url

    def __repr__(self) -> str:
        return "CuidasaClient()"

    async def get_connection(self) -> dict[str, Any]:
        return await self._request("GET", "/connection")

    async def set_house(self, name: str, country_code: str) -> dict[str, Any]:
        return await self._request("PUT", "/connection/house", {"name": name, "country_code": country_code})

    async def get_rooms(self) -> list[dict[str, Any]]:
        return (await self._request("GET", "/rooms"))["rooms"]

    async def get_equipment(self) -> list[dict[str, Any]]:
        return (await self._request("GET", "/equipment"))["equipment"]

    async def put_inventory(
        self, rooms: list[dict[str, Any]], equipment: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"rooms": rooms}
        if equipment:
            body["equipment"] = equipment
        return await self._request("PUT", "/inventory", body)

    async def get_summary(self) -> dict[str, Any]:
        """Contagens e tarefas do plano da casa ligada (HA4). Sem direito ao plano, um item só, «Renove o plano»."""
        return await self._request("GET", "/summary")

    async def post_event(self, body: dict[str, Any]) -> dict[str, Any]:
        """Disparo de sensor (HA3): `log` vai ao histórico do cômodo; `open_problem` abre problema sem diagnóstico."""
        return await self._request("POST", "/events", body)

    async def disconnect(self) -> None:
        await self._request("DELETE", "/connection")

    async def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        try:
            async with self._session.request(
                method, f"{self._base_url}{path}", json=body, headers=self._headers, timeout=_TIMEOUT
            ) as resp:
                if resp.status == 204:
                    return None
                try:
                    data = await resp.json(content_type=None)
                except ValueError:
                    data = None
                if resp.status < 400:
                    return data
                code = None
                if isinstance(data, dict) and isinstance(data.get("error"), dict):
                    code = str(data["error"].get("code"))[:40]
                raise _error_for(resp.status, code)
        except (TimeoutError, aiohttp.ClientError) as err:
            raise CuidasaConnectionError(code=type(err).__name__) from None


def _error_for(status: int, code: str | None) -> CuidasaError:
    if status == 401:
        return CuidasaAuthError(status, code)
    if status == 403 and code == "TERMS_OUTDATED":
        return CuidasaTermsOutdated(status, code)
    if status == 426:
        return CuidasaClientOutdated(status, code)
    return CuidasaApiError(status, code)
