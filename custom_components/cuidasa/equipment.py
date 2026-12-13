"""Dispositivo do HA → equipamento do Cuidasa (docs/SPEC-homeassistant.md §6.2): sugestão de categoria, item do catálogo
e se vem marcado. A integração sugere, o usuário confirma.

O equipamento do Cuidasa é coisa da casa que pede manutenção; o dispositivo do HA é qualquer coisa com rede. Serviços,
telefones e dispositivos que só têm sensor, botão ou evento não aparecem (sensor é fonte de evento, HA3). Do
dispositivo só saem nome, fabricante e modelo; número de série, MAC, IP, firmware e ids nunca saem (§8).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .rooms import plain

MAX_EQUIPMENT_PER_SYNC = 100  # INTEGRATION_LIMITS.equipment_per_sync = teto de equipamentos da casa


@dataclass(frozen=True)
class DeviceSignals:
    """O que o registro do HA diz de um dispositivo, já reduzido ao que a sugestão usa."""

    name: str
    manufacturer: str | None = None
    model: str | None = None
    service: bool = False
    platforms: frozenset[str] = frozenset()  # integrações das entidades e das config entries do dispositivo
    domains: frozenset[str] = frozenset()  # domínios das entidades (climate, cover, sensor…)
    device_classes: frozenset[str] = frozenset()  # "<domínio>.<device_class>", ex.: "binary_sensor.smoke"
    cools: bool = False  # algum `climate` tem modo `cool`/`heat_cool` (só aí é ar condicionado)
    child_lock: bool = False  # `lock` de categoria config/diagnostic: trava do aparelho, fora de `domains`


@dataclass(frozen=True)
class Suggestion:
    category: str
    catalog_key: str | None
    checked: bool


_EXCLUDED_PLATFORMS = frozenset({"mobile_app"})
_EXCLUDED_DOMAINS = frozenset({"device_tracker", "person"})
_SAFETY_CLASSES = frozenset({"binary_sensor.smoke", "binary_sensor.carbon_monoxide", "binary_sensor.gas"})
_DOOR_CLASSES = frozenset({"cover.garage", "cover.gate", "cover.door"})
_APPLIANCE_PLATFORMS = frozenset({"home_connect", "miele", "lg_thinq", "electrolux"})
_POWER_PLATFORMS = frozenset(
    {"solaredge", "enphase_envoy", "fronius", "sma", "huawei_solar", "solax", "wallbox", "easee", "ohme", "zaptec"}
)

# Ordem importa: «máquina de lavar louça» é louça, não roupa. Cada palavra-chave casa com o começo de uma palavra.
_APPLIANCES: tuple[tuple[str | None, tuple[str, ...]], ...] = (
    ("maquina_lavar_loucas", ("louca", "lava-louca", "dishwasher", "lave-vaisselle")),
    ("maquina_lavar_roupa", ("maquina de lavar", "lavar roupa", "lavadora", "washer", "washing machine", "lave-linge")),
    (None, ("secadora", "maquina de secar", "dryer", "tumble")),
    ("geladeira", ("geladeira", "frigorifico", "fridge", "refrigerator", "freezer", "congelador")),
    ("forno", ("forno", "oven", "micro-ondas", "microondas", "microwave")),
    ("fogao_cooktop", ("fogao", "cooktop", "hob", "induction")),
    ("coifa", ("coifa", "depurador", "range hood", "cooker hood")),
)
_POWER_WORDS = ("inversor", "inverter", "solar", "fotovolta", "carregador", "charger", "wallbox", "evse", "quadro")
_PUMP_WORDS = ("bomba", "pump")


def _has_word(text: str, words: tuple[str, ...]) -> bool:
    """Começo de palavra («quadro» casa «quadros», «solar» casa «solares»)."""
    return any(re.search(rf"\b{re.escape(word)}", text) for word in words)


def _has_whole_word(text: str, words: tuple[str, ...]) -> bool:
    """Palavra inteira, com plural: «hob» não casa «hobby», «forno» não casa «fornalha»."""
    return any(re.search(rf"\b{re.escape(word)}(s|es)?\b", text) for word in words)


def suggest_equipment(device: DeviceSignals) -> Suggestion | None:
    """Categoria, item do catálogo e marcação padrão; None = não é equipamento (não aparece na lista)."""
    if device.service or device.platforms & _EXCLUDED_PLATFORMS or device.domains & _EXCLUDED_DOMAINS:
        return None
    domains, classes = device.domains, device.device_classes
    text = plain(" ".join(part for part in (device.name, device.manufacturer, device.model) if part))

    if "climate" in domains:  # válvula de radiador e termostato de caldeira: climatização sem item do catálogo
        return Suggestion("climatizacao", "ar_condicionado" if device.cools else None, True)
    if "water_heater" in domains:
        return Suggestion("agua_quente", None, True)
    # trava infantil (#1879): `lock` de configuração, ou ao lado de luz/sirene, é do aparelho, não é fechadura da casa;
    # e a sirene dele é o som do aparelho, não um alarme
    appliance_lock = device.child_lock or ("lock" in domains and bool(domains & {"light", "siren"}))
    if "lock" in domains and not appliance_lock:
        return Suggestion("janelas_portas", "fechadura", True)
    if "cover" in domains:
        if classes & _DOOR_CLASSES:
            return Suggestion("janelas_portas", "porta", True)
        if "cover.window" in classes:
            return Suggestion("janelas_portas", "janela", True)
        return Suggestion("janelas_portas", "estore_exterior", True)
    if "valve" in domains:
        return Suggestion("agua", "registro_agua" if "valve.water" in classes else None, True)
    if _has_word(text, _PUMP_WORDS) and domains & {"switch", "sensor", "binary_sensor"}:
        return Suggestion("agua", None, True)
    if classes & _SAFETY_CLASSES or ("siren" in domains and not appliance_lock):
        return Suggestion("seguranca", None, True)
    for key, words in _APPLIANCES:
        if _has_whole_word(text, words):
            return Suggestion("cozinha_eletro", key, True)
    if device.platforms & _APPLIANCE_PLATFORMS:
        return Suggestion("cozinha_eletro", None, True)
    if device.platforms & _POWER_PLATFORMS or _has_word(text, _POWER_WORDS):
        return Suggestion("eletrica", None, False)
    if appliance_lock:
        return Suggestion("outro", None, False)
    if "switch" in domains:
        return Suggestion("automacao", None, False)
    if "light" in domains:
        return Suggestion("eletrica", "luminaria", False)
    if "fan" in domains:
        return Suggestion("eletrica", "ventilador_teto", False)
    if "humidifier" in domains:
        return Suggestion("climatizacao", None, False)
    if domains & {"vacuum", "lawn_mower", "media_player", "remote"} or "ipp" in device.platforms:
        return Suggestion("outro", None, False)
    return None  # só sensor, binary_sensor, event, button, update, câmera…
