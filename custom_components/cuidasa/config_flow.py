"""Config flow da integração Cuidasa (docs/SPEC-homeassistant.md §3, HA1b).

Passos: Ligar (token gerado no app) → Casa (só token de «casa nova») → Cômodos (área → cômodo existente, criar ou
ignorar) → Equipamentos (dispositivos sugeridos pela §6.2, HA2) → Já existe? (só se o app já tem um parecido no mesmo
cômodo) → Revisão (nomes editáveis; confirmar envia PUT /v1/inventory). Reauth troca o token da mesma casa sem perder o
mapeamento, que mora no Cuidasa (vínculos por casa) e é refeito pelo mesmo ref. Reconfigurar refaz Cômodos → Revisão com
o token guardado: é como o usuário sincroniza de novo (o que ele editou no app vence, no servidor).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    CountrySelector,
    EntitySelector,
    EntitySelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import equipment as equipment_rules
from .api import (
    CuidasaApiError,
    CuidasaAuthError,
    CuidasaClient,
    CuidasaClientOutdated,
    CuidasaConnectionError,
    CuidasaError,
    CuidasaTermsOutdated,
    equipment_ref,
    room_ref,
)
from .const import (
    CONF_FROM_CUIDASA,
    CONF_HOUSE_ID,
    CONF_HOUSE_NAME,
    CONF_SENSORS_LOG,
    CONF_SENSORS_PROBLEM,
    CONF_TOKEN,
    CONF_UNCHECKED,
    DOMAIN,
    FROM_SUMMARY,
    FROM_TASKS,
    MAX_ROOMS_PER_SYNC,
    SENSOR_KINDS,
    SIGNUP_URL,
)
from .equipment import DeviceSignals, Suggestion, suggest_equipment
from .rooms import clean_name, same_name, suggest_room_type

TOKEN_PATTERN = re.compile(r"^cuidasa_[A-Za-z0-9_-]{43}$")
CREATE = "create"
IGNORE = "ignore"
LINK = "room:"
SAME = "equipment:"
NEW = "new"

TOKEN_SCHEMA = vol.Schema({vol.Required(CONF_TOKEN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))})

_REVIEW_ERRORS = {
    "ROOM_LIMIT": "room_limit",
    "SYNC_LIMIT": "sync_limit",
    "VALIDATION_ERROR": "invalid_name",
    "EQUIPMENT_LIMIT": "equipment_limit",
    # o inventário do app mudou entre a leitura e o envio (equipamento apagado ou vinculado por outra instalação)
    "EQUIPMENT_ALREADY_LINKED": "equipment_changed",
    "EQUIPMENT_NOT_IN_HOUSE": "equipment_changed",
}


# o usuário resolve no passo Equipamentos (desmarcar, ou reler o que o app tem agora), não na Revisão
_BACK_TO_EQUIPMENT = {"equipment_limit", "equipment_changed"}


@dataclass
class _Device:
    """Dispositivo candidato a equipamento. Ao Cuidasa vão só nome, fabricante e modelo (nunca ids nem série)."""

    device_id: str
    label: str  # nome no formulário: «Nome (Área)», único
    name: str
    manufacturer: str | None
    model: str | None
    area_id: str | None
    suggestion: Suggestion
    linked: bool = False


def _short(text: str | None) -> str | None:
    return clean_name(text) if text else None


def _base_error(err: CuidasaError) -> str:
    if isinstance(err, CuidasaAuthError):
        return "invalid_auth"
    if isinstance(err, CuidasaTermsOutdated):
        return "terms_outdated"
    if isinstance(err, CuidasaClientOutdated):
        return "client_outdated"
    if isinstance(err, CuidasaConnectionError):
        return "cannot_connect"
    if isinstance(err, CuidasaApiError) and err.status == 404:
        return "not_enabled"  # flag HA_INTEGRATION desligada para esta conta
    if isinstance(err, CuidasaApiError) and err.status == 429:
        return "rate_limited"
    return "unknown"


class CuidasaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Liga uma casa do Cuidasa a este Home Assistant."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return CuidasaOptionsFlow()

    def __init__(self) -> None:
        self._token = ""
        self._client: CuidasaClient | None = None
        self._house_id = ""
        self._house_name = ""
        self._ref_salt = ""
        self._areas: dict[str, str] = {}  # nome da área → area_id (nomes são únicos no registro de áreas)
        self._room_options: list[SelectOptionDict] = []
        self._defaults: dict[str, str] = {}
        self._choices: dict[str, str] = {}
        self._room_refs: dict[
            str, str
        ] = {}  # ref de área já vinculada → room_id (GET /v1/rooms; várias áreas por cômodo)
        self._equipment_error: str | None = None  # erro da Revisão que só se resolve no passo Equipamentos
        self._devices: dict[str, _Device] = {}
        self._existing: list[dict[str, Any]] = []
        self._chosen: list[str] = []
        self._matches: dict[str, str] = {}  # device_id → equipment_id («é o mesmo»)
        self._unchecked: set[str] = set()  # desmarcados em sincronizações anteriores (#1879)

    @property
    def _api(self) -> CuidasaClient:
        if self._client is None:  # os passos depois de «Ligar» só existem com o token validado
            raise RuntimeError("token not validated")
        return self._client

    def _new_client(self, token: str) -> CuidasaClient:
        return CuidasaClient(async_get_clientsession(self.hass), token, HA_VERSION)

    async def _validate_token(self, user_input: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, str]]:
        token = str(user_input[CONF_TOKEN]).strip()
        if not TOKEN_PATTERN.match(token):
            return None, {CONF_TOKEN: "invalid_token_format"}
        client = self._new_client(token)
        try:
            conn = await client.get_connection()
        except CuidasaError as err:
            return None, {"base": _base_error(err)}
        self._token, self._client = token, client
        return conn, {}

    # --- Ligar ------------------------------------------------------------------------------------------------------
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            conn, errors = await self._validate_token(user_input)
            if conn is not None:
                if conn.get("needs_house") or not conn.get("house"):
                    return await self.async_step_house()
                return await self._house_ready(conn["house"], conn["ref_salt"])
        return self.async_show_form(
            step_id="user", data_schema=TOKEN_SCHEMA, errors=errors, description_placeholders={"signup_url": SIGNUP_URL}
        )

    async def _house_ready(self, house: Mapping[str, Any], ref_salt: str) -> ConfigFlowResult:
        self._house_id, self._house_name, self._ref_salt = house["id"], house["name"], ref_salt
        await self.async_set_unique_id(self._house_id)
        self._abort_if_unique_id_configured()
        return await self.async_step_rooms()

    # --- Casa (só «casa nova») -------------------------------------------------------------------------------------
    async def async_step_house(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = clean_name(user_input["name"])
            if name is None:
                errors["name"] = "invalid_name"
            else:
                try:
                    result = await self._api.set_house(name, user_input["country"])
                    return await self._house_ready(result["house"], result["ref_salt"])
                except CuidasaApiError as err:
                    if err.code == "HOUSE_ALREADY_SET":  # outra tentativa deste mesmo token já criou a casa
                        try:
                            conn = await self._api.get_connection()
                            return await self._house_ready(conn["house"], conn["ref_salt"])
                        except CuidasaError as again:
                            errors["base"] = _base_error(again)
                    else:
                        errors["base"] = {"HOUSE_LIMIT": "house_limit", "VALIDATION_ERROR": "invalid_house"}.get(
                            err.code or "", _base_error(err)
                        )
                except CuidasaError as err:
                    errors["base"] = _base_error(err)
        country = self.hass.config.country
        schema = vol.Schema(
            {
                vol.Required("name", default=self.hass.config.location_name or ""): TextSelector(),
                (vol.Required("country", default=country) if country else vol.Required("country")): CountrySelector(),
            }
        )
        return self.async_show_form(step_id="house", data_schema=schema, errors=errors)

    # --- Cômodos ----------------------------------------------------------------------------------------------------
    async def async_step_rooms(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is None:
            try:
                await self._load_rooms()
            except CuidasaError as err:
                return self.async_abort(reason=_base_error(err))
            if not self._areas:
                self._choices = {}
                return await self.async_step_equipment()
        else:
            choices = {name: str(user_input.get(name, self._defaults[name])) for name in self._areas}
            if sum(choice != IGNORE for choice in choices.values()) > MAX_ROOMS_PER_SYNC:
                errors["base"] = "too_many_rooms"
            else:
                self._choices = choices
                return await self.async_step_equipment()

        select = SelectSelector(
            SelectSelectorConfig(
                options=self._room_options, translation_key="room_action", mode=SelectSelectorMode.DROPDOWN
            )
        )
        schema = vol.Schema({vol.Optional(name, default=self._defaults[name]): select for name in self._areas})
        return self.async_show_form(
            step_id="rooms",
            data_schema=schema,
            errors=errors,
            description_placeholders={"house": self._house_name},
        )

    async def _load_rooms(self) -> None:
        rooms = await self._api.get_rooms()
        self._room_options = [
            SelectOptionDict(value=CREATE, label="Create room"),
            SelectOptionDict(value=IGNORE, label="Ignore"),
            *(SelectOptionDict(value=f"{LINK}{room['id']}", label=room["name"]) for room in rooms),
        ]
        devices, entities = dr.async_get(self.hass), er.async_get(self.hass)
        self._areas, self._defaults = {}, {}
        self._room_refs = {ref: room["id"] for room in rooms for ref in room.get("refs") or []}
        for area in sorted(ar.async_get(self.hass).async_list_areas(), key=lambda a: a.name.casefold()):
            self._areas[area.name] = area.id
            linked = self._room_refs.get(room_ref(self._ref_salt, area.id))
            # já vinculada (reinstalar, reconfigurar): o vínculo vence o nome, que pode ter mudado no app
            match = (
                {"id": linked} if linked else next((room for room in rooms if same_name(room["name"], area.name)), None)
            )
            has_devices = any(
                device.entry_type is not dr.DeviceEntryType.SERVICE
                for device in dr.async_entries_for_area(devices, area.id)
            ) or bool(er.async_entries_for_area(entities, area.id))
            if match is not None:
                self._defaults[area.name] = f"{LINK}{match['id']}"
            else:
                self._defaults[area.name] = CREATE if has_devices else IGNORE

    # --- Equipamentos ----------------------------------------------------------------------------------------------
    async def async_step_equipment(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if self._equipment_error:  # voltou da Revisão (teto da casa, inventário do app mudou): relê e mostra o motivo
            errors["base"], self._equipment_error = self._equipment_error, None
        if user_input is None:
            self._devices = self._collect_devices()
            if not self._devices:
                self._chosen = []
                return await self.async_step_review()
            try:
                self._existing = await self._api.get_equipment()
            except CuidasaError as err:
                return self.async_abort(reason=_base_error(err))
            linked = {item["ref"] for item in self._existing if item.get("ref")}
            for device in self._devices.values():
                device.linked = equipment_ref(self._ref_salt, device.device_id) in linked
        else:
            chosen = [device_id for device_id in user_input.get("devices", []) if device_id in self._devices]
            if len(chosen) > equipment_rules.MAX_EQUIPMENT_PER_SYNC:
                errors["base"] = "too_many_equipment"
            else:
                self._chosen = chosen
                self._matches = {}
                return await self.async_step_equipment_match()

        options = [SelectOptionDict(value=d.device_id, label=d.label) for d in self._devices.values()]
        checked = [
            d.device_id
            for d in self._devices.values()
            if (d.linked or d.suggestion.checked) and d.device_id not in self._unchecked
        ]
        select = SelectSelector(SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.LIST))
        schema = vol.Schema({vol.Optional("devices", default=checked): select})
        return self.async_show_form(
            step_id="equipment",
            data_schema=schema,
            errors=errors,
            description_placeholders={"house": self._house_name},
        )

    def _collect_devices(self) -> dict[str, _Device]:
        """Dispositivos do HA com sugestão (§6.2), por rótulo. Sensores, serviços e telefones ficam de fora."""
        devices, entities, areas = dr.async_get(self.hass), er.async_get(self.hass), ar.async_get(self.hass)
        found: list[_Device] = []
        for device in devices.devices:  # iterar dá as entradas (o acesso como mapa está obsoleto)
            if device.disabled_by is not None:
                continue
            device_entities = er.async_entries_for_device(entities, device.id)
            platforms = {entity.platform for entity in device_entities}
            if entry := self.hass.config_entries.async_get_entry(device.config_entry_id):
                platforms.add(entry.domain)
            name = clean_name(device.name_by_user or device.name or device.model or "") or "Device"
            # ar condicionado só se algum `climate` resfria (válvula de radiador também é climate)
            cools = any(
                {"cool", "heat_cool"} & set(state.attributes.get("hvac_modes") or [])
                for entity in device_entities
                if entity.domain == "climate" and (state := self.hass.states.get(entity.entity_id)) is not None
            )
            # `lock` de configuração/diagnóstico não é a função do dispositivo: é a trava dele (#1879)
            child_locks = {e.entity_id for e in device_entities if e.domain == "lock" and e.entity_category}
            signals = DeviceSignals(
                cools=cools,
                child_lock=bool(child_locks),
                name=name,
                manufacturer=device.manufacturer,
                model=device.model,
                service=device.entry_type is dr.DeviceEntryType.SERVICE,
                platforms=frozenset(platforms),
                domains=frozenset(e.domain for e in device_entities if e.entity_id not in child_locks),
                device_classes=frozenset(
                    f"{entity.domain}.{entity.device_class or entity.original_device_class}"
                    for entity in device_entities
                    if entity.device_class or entity.original_device_class
                ),
            )
            suggestion = suggest_equipment(signals)
            if suggestion is None:
                continue
            area_id = device.area_id or next((e.area_id for e in device_entities if e.area_id), None)
            area = areas.async_get_area(area_id) if area_id else None
            found.append(
                _Device(
                    device_id=device.id,
                    label=f"{name} ({area.name})" if area else name,
                    name=name,
                    manufacturer=_short(device.manufacturer),
                    model=_short(device.model),
                    area_id=area_id,
                    suggestion=suggestion,
                )
            )
        found.sort(key=lambda d: d.label.casefold())
        seen: dict[str, int] = {}
        for device in found:  # o rótulo vira chave do formulário: precisa ser único, também contra os nomes de área
            base = device.label
            seen[base] = seen.get(base, 0) + 1
            if seen[base] > 1 or base in self._areas:
                device.label = f"{base} #{seen[base] + (1 if base in self._areas else 0)}"
        return {device.device_id: device for device in found}

    def _area_choice(self, area_id: str) -> str:
        name = next((n for n, a in self._areas.items() if a == area_id), None)
        return self._choices.get(name or "", "")

    def _room_id_of(self, area_id: str | None) -> str | None:
        """Cômodo do Cuidasa em que a área cai: o escolhido agora («cômodo existente») ou o já vinculado pelo ref.
        Área ignorada agora não leva equipamento a cômodo nenhum, mesmo com vínculo antigo."""
        if area_id is None or self._area_choice(area_id) == IGNORE:
            return None
        choice = self._area_choice(area_id)
        if choice.startswith(LINK):
            return choice.removeprefix(LINK)
        return self._room_refs.get(room_ref(self._ref_salt, area_id))

    def _candidates(self, device: _Device) -> list[tuple[dict[str, Any], bool]]:
        """«Já existe?» (§4.5): equipamento do app sem vínculo, no mesmo cômodo ou sem cômodo (onboarding, #1880).
        Semelhança forte: mesmo fabricante e modelo, ou mesmo item do catálogo; fraca: só a mesma categoria, sem item.
        Fortes primeiro e, entre iguais, o do mesmo cômodo."""
        room_id = self._room_id_of(device.area_id)
        if device.linked:
            return []
        key = device.suggestion.catalog_key
        pair = ((device.manufacturer or "").casefold(), (device.model or "").casefold())

        def strength(item: dict[str, Any]) -> bool | None:
            if item.get("ref") or item.get("room_id") not in (None, room_id):
                return None
            if all(pair) and pair == (
                (item.get("manufacturer") or "").casefold(),
                (item.get("model") or "").casefold(),
            ):
                return True
            if key:
                return True if item.get("catalog_key") == key else None
            weak = item.get("catalog_key") is None and item.get("category") == device.suggestion.category
            return False if weak else None

        found = [(item, strong) for item in self._existing if (strong := strength(item)) is not None]
        return sorted(found, key=lambda pair: (not pair[1], pair[0].get("room_id") is None))

    async def async_step_equipment_match(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        asking = {
            self._devices[device_id].label: (device_id, candidates)
            for device_id in self._chosen
            if (candidates := self._candidates(self._devices[device_id]))
        }
        if not asking:
            return await self.async_step_review()
        errors: dict[str, str] = {}
        if user_input is not None:
            matches = {
                device_id: str(user_input.get(label, NEW)).removeprefix(SAME)
                for label, (device_id, _) in asking.items()
                if str(user_input.get(label, NEW)).startswith(SAME)
            }
            if len(set(matches.values())) < len(matches):
                errors["base"] = "same_equipment_twice"
            else:
                self._matches = matches
                return await self.async_step_review()

        fields: dict[Any, Any] = {}
        # quantos aparelhos escolhidos disputam cada item: um genérico sem cômodo só vem pré-escolhido sem disputa
        claims = Counter(
            (d.suggestion.category, d.suggestion.catalog_key)
            for d in (self._devices[device_id] for device_id in self._chosen)
            if not d.linked
        )
        taken: set[str] = set()
        for label, (device_id, candidates) in asking.items():
            options = [
                *(SelectOptionDict(value=f"{SAME}{item['id']}", label=item["name"]) for item, _ in candidates),
                SelectOptionDict(value=NEW, label="New home item"),
            ]
            select = SelectSelector(
                SelectSelectorConfig(options=options, translation_key="equipment_match", mode=SelectSelectorMode.LIST)
            )
            # «é o mesmo» pré-escolhido só com semelhança forte (um vínculo errado não se desfaz pelo HA)
            suggestion = self._devices[device_id].suggestion
            alone = claims[(suggestion.category, suggestion.catalog_key)] == 1
            default = NEW
            for item, strong in candidates:
                if strong and item["id"] not in taken and (item.get("room_id") or alone):
                    default = f"{SAME}{item['id']}"
                    taken.add(item["id"])
                    break
            fields[vol.Required(label, default=default)] = select
        return self.async_show_form(step_id="equipment_match", data_schema=vol.Schema(fields), errors=errors)

    def _equipment_payload(self, names: dict[str, str]) -> list[dict[str, Any]]:
        payload: list[dict[str, Any]] = []
        for device_id in self._chosen:
            device = self._devices[device_id]
            item: dict[str, Any] = {
                "ref": equipment_ref(self._ref_salt, device_id),
                "room_ref": room_ref(self._ref_salt, device.area_id)
                if device.area_id and self._area_choice(device.area_id) != IGNORE
                else None,
                "category": device.suggestion.category,
                "catalog_key": device.suggestion.catalog_key,
                "name": names.get(device_id, device.name),
                "manufacturer": device.manufacturer,
                "model": device.model,
            }
            if device_id in self._matches:
                item["equipment_id"] = self._matches[device_id]
            payload.append(item)
        return payload

    # --- Revisão ----------------------------------------------------------------------------------------------------
    async def async_step_review(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        to_create = [name for name, choice in self._choices.items() if choice == CREATE]
        to_link = {name: choice.removeprefix(LINK) for name, choice in self._choices.items() if choice.startswith(LINK)}
        # nome editável só do equipamento que nasce agora: vinculado ou «é o mesmo» já é do app
        new_equipment = [
            self._devices[d] for d in self._chosen if d not in self._matches and not self._devices[d].linked
        ]
        errors: dict[str, str] = {}
        if user_input is not None:
            payload: list[dict[str, Any]] = []
            for name in to_create:
                room_name = clean_name(str(user_input.get(name, "")))
                if room_name is None:
                    errors[name] = "invalid_name"
                    continue
                create = {"name": room_name, "room_type": suggest_room_type(name)}
                payload.append({"ref": room_ref(self._ref_salt, self._areas[name]), "target": {"create": create}})
            payload.extend(
                {"ref": room_ref(self._ref_salt, self._areas[name]), "target": {"room_id": room_id}}
                for name, room_id in to_link.items()
            )
            names: dict[str, str] = {}
            for device in new_equipment:
                equipment_name = clean_name(str(user_input.get(device.label, device.name)))
                if equipment_name is None:
                    errors[device.label] = "invalid_name"
                else:
                    names[device.device_id] = equipment_name
            equipment = self._equipment_payload(names)
            if not errors:
                try:
                    if payload or equipment:
                        await self._api.put_inventory(payload, equipment)
                except CuidasaApiError as err:
                    errors["base"] = _REVIEW_ERRORS.get(err.code or "", _base_error(err))
                    if errors["base"] in _BACK_TO_EQUIPMENT:
                        self._equipment_error = errors["base"]
                        return await self.async_step_equipment()
                except CuidasaError as err:
                    errors["base"] = _base_error(err)
                else:
                    suggested = {d.device_id for d in self._devices.values() if d.linked or d.suggestion.checked}
                    unchecked = sorted((self._unchecked | suggested) - set(self._chosen))
                    if self.source == SOURCE_RECONFIGURE:
                        return self.async_update_reload_and_abort(
                            self._get_reconfigure_entry(), data_updates={CONF_UNCHECKED: unchecked}
                        )
                    return self.async_create_entry(
                        title=self._house_name,
                        data={
                            CONF_TOKEN: self._token,
                            CONF_HOUSE_ID: self._house_id,
                            CONF_HOUSE_NAME: self._house_name,
                            **({CONF_UNCHECKED: unchecked} if unchecked else {}),
                        },
                    )
        fields: dict[Any, Any] = {
            vol.Required(name, default=clean_name(name) or ""): TextSelector() for name in to_create
        }
        fields.update({vol.Required(d.label, default=d.name): TextSelector() for d in new_equipment})
        return self.async_show_form(
            step_id="review",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={
                "create": str(len(to_create)),
                "link": str(len(to_link)),
                "equipment": str(len(self._chosen)),
                "house": self._house_name,
            },
        )

    # --- Reconfigurar (sincronizar de novo) ---------------------------------------------------------------------------
    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        client = self._new_client(entry.data[CONF_TOKEN])
        try:
            conn = await client.get_connection()
        except CuidasaError as err:
            return self.async_abort(reason=_base_error(err))
        house = conn.get("house") or {}
        if house.get("id") != entry.unique_id:
            return self.async_abort(reason="wrong_house")
        self._token, self._client = entry.data[CONF_TOKEN], client
        self._house_id, self._house_name, self._ref_salt = house["id"], house["name"], conn["ref_salt"]
        self._unchecked = set(entry.data.get(CONF_UNCHECKED, []))
        return await self.async_step_rooms()

    # --- Reauth -----------------------------------------------------------------------------------------------------
    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            conn, errors = await self._validate_token(user_input)
            if conn is not None:
                house = conn.get("house") or {}
                if conn.get("needs_house") or house.get("id") != entry.unique_id:
                    errors = {"base": "wrong_house"}
                else:
                    return self.async_update_reload_and_abort(entry, data_updates={CONF_TOKEN: self._token})
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=TOKEN_SCHEMA,
            errors=errors,
            description_placeholders={"house": entry.title},
        )


class CuidasaOptionsFlow(OptionsFlowWithReload):
    """Opções (§3 passo 8): sensores que abrem problema ou só registram no histórico (HA3) e o que vem do Cuidasa (HA4).

    Nenhuma escolha = nada (o padrão), nos dois sentidos. Salvar recarrega a entrada.
    """

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        options = self.config_entry.options
        if user_input is not None:
            problem = list(user_input.get(CONF_SENSORS_PROBLEM, []))
            log = list(user_input.get(CONF_SENSORS_LOG, []))
            if set(problem) & set(log):
                errors["base"] = "sensor_in_both"
            else:
                return self.async_create_entry(
                    data={
                        CONF_FROM_CUIDASA: list(user_input.get(CONF_FROM_CUIDASA, [])),
                        CONF_SENSORS_PROBLEM: problem,
                        CONF_SENSORS_LOG: log,
                    }
                )
            options = user_input
        sensors = EntitySelector(
            EntitySelectorConfig(
                multiple=True, filter=[{"domain": "binary_sensor", "device_class": list(SENSOR_KINDS)}]
            )
        )
        select = SelectSelector(
            SelectSelectorConfig(
                options=[FROM_SUMMARY, FROM_TASKS],
                multiple=True,
                translation_key=CONF_FROM_CUIDASA,
                mode=SelectSelectorMode.LIST,
            )
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_SENSORS_PROBLEM, default=options.get(CONF_SENSORS_PROBLEM, [])): sensors,
                    vol.Optional(CONF_SENSORS_LOG, default=options.get(CONF_SENSORS_LOG, [])): sensors,
                    vol.Optional(CONF_FROM_CUIDASA, default=options.get(CONF_FROM_CUIDASA, [])): select,
                }
            ),
            errors=errors,
            description_placeholders={"house": self.config_entry.title},
        )
