"""Constantes da integração Cuidasa (docs/SPEC-homeassistant.md §4 e §5)."""

from typing import Final

DOMAIN: Final = "cuidasa"
# Igual ao "version" do manifest.json: vai no User-Agent, e a API recusa abaixo de 0.1.0 com 426 CLIENT_OUTDATED.
VERSION: Final = "1.0.2"
API_URL: Final = "https://api.cuidasa.app/api/integrations/v1"
SIGNUP_URL: Final = "https://cuidasa.app/?utm_source=home_assistant&utm_medium=integration"

CONF_TOKEN: Final = "token"  # noqa: S105 - nome do campo, não um segredo
CONF_HOUSE_ID: Final = "house_id"
CONF_HOUSE_NAME: Final = "house_name"
# device_id que o usuário desmarcou no passo «Equipamentos»: fica só no HA, para não voltar marcado (#1879).
CONF_UNCHECKED: Final = "unchecked_devices"

# Teto da API por sincronização (INTEGRATION_LIMITS.rooms_per_sync) e dos nomes (1 a 60 caracteres).
MAX_ROOMS_PER_SYNC: Final = 50
MAX_NAME_LENGTH: Final = 60

ISSUE_TERMS_OUTDATED: Final = "terms_outdated"

# O que vem do Cuidasa (§7, HA4): opção da entrada, várias escolhas; vazia = nada (o padrão).
CONF_FROM_CUIDASA: Final = "from_cuidasa"
FROM_SUMMARY: Final = "summary"  # sensores: problemas abertos, tarefas vencidas, próxima tarefa
FROM_TASKS: Final = "tasks"  # lista de to-do com as tarefas do plano, somente leitura

# Sensores → Cuidasa (§3 passo 8a, HA3): duas listas de entidades nas opções; fora delas = nada (o padrão).
CONF_SENSORS_PROBLEM: Final = "sensors_open_problem"  # abrem problema (sem diagnóstico: pede foto ou descrição no app)
CONF_SENSORS_LOG: Final = "sensors_log"  # só registram no histórico do cômodo
ACTION_OPEN_PROBLEM: Final = "open_problem"
ACTION_LOG: Final = "log"
# device_class do binary_sensor → kind da API
SENSOR_KINDS: Final = {"moisture": "leak", "smoke": "smoke", "carbon_monoxide": "co", "gas": "gas"}
