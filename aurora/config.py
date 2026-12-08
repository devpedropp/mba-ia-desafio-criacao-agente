"""Configuração central: caminhos, modelos e variáveis do .env."""

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

DADOS_DIR = RAIZ / "dados"
DATA_DIR = Path(os.environ.get("AURORA_DATA_DIR") or RAIZ / "var")
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Banco do condomínio (reservas, visitantes, sessões, confirmações).
DB_PATH = DATA_DIR / "aurora.db"
# Banco das sessões do ADK (eventos e state), via SqliteSessionService.
SESSOES_DB_PATH = DATA_DIR / "sessoes_adk.db"

MODELO_COORDENADOR = os.environ.get("MODELO_COORDENADOR") or "gemini-3.1-flash-lite"
MODELO_ESPECIALISTAS = os.environ.get("MODELO_ESPECIALISTAS") or "gemini-3.5-flash-lite"

# Igual ao nome da pasta do agente em aurora/agentes/: assim o `adk web`, apontado
# para o mesmo banco de sessões, abre as sessões criadas pela API.
APP_NAME = "assistente_aurora"

# Chave do state da sessão onde fica o apartamento autenticado.
# Só é gravada na criação da sessão (aurora/api.py) e nenhuma tool a altera.
STATE_APARTAMENTO = "apartamento"
