"""Área do HA → cômodo do Cuidasa (docs/SPEC-homeassistant.md §6.1): tipo sugerido e nome limpo."""

from __future__ import annotations

import re
import unicodedata

from .const import MAX_NAME_LENGTH

# Ordem importa: «banheiro da suíte» é banheiro; «sala de jantar» é sala. Cada palavra-chave casa com o começo de uma
# palavra (sem acento, minúsculas), então «quartos» é quarto e «salão» não é sala.
_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("kitchen", ("cozinha", "kitchen")),
    ("bathroom", ("banh", "casa de banho", "wc", "lavabo", "bathroom", "toilet")),
    ("bedroom", ("quarto", "suite", "bedroom")),
    ("living_room", ("sala", "estar", "jantar", "living", "dining")),
    ("laundry", ("lavandaria", "lavanderia", "laundry")),
    ("garage", ("garagem", "garage")),
    (
        "outdoor",
        ("varanda", "jardim", "quintal", "terraco", "piscina", "entrada", "garden", "terrace", "balcony", "pool"),
    ),
)


def plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def suggest_room_type(area_name: str) -> str:
    """Tipo do cômodo pela palavra-chave do nome; `other` quando nenhuma casa."""
    text = plain(area_name)
    for room_type, keywords in _KEYWORDS:
        if any(re.search(rf"\b{re.escape(keyword)}", text) for keyword in keywords):
            return room_type
    return "other"


def clean_name(name: str) -> str | None:
    """Nome como a API aceita: sem controles nem caracteres de formatação, aparado, até 60. Vazio → None."""
    kept = "".join(ch for ch in name if unicodedata.category(ch) not in ("Cc", "Cf"))
    kept = kept.strip()[:MAX_NAME_LENGTH].strip()
    return kept or None


def same_name(a: str, b: str) -> bool:
    """Área e cômodo com o mesmo nome (sem acento, caixa ou espaço nas pontas) viram sugestão de vínculo."""
    return plain(a).strip() == plain(b).strip()
