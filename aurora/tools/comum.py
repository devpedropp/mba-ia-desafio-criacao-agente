"""Helpers compartilhados pelas tools.

Garantia 2 (cada sessão pertence a um apartamento): `apartamento_da_sessao` é a
ÚNICA forma de uma tool descobrir o apartamento. Ele vem do registro gravado em
POST /sessoes (tabela `sessoes`), conferido com o state da sessão do ADK. Nenhuma
tool recebe apartamento como parâmetro, então o modelo não tem como escolhê-lo.
"""

import unicodedata
from datetime import date

from google.adk.tools.tool_context import ToolContext

from aurora import db
from aurora.config import STATE_APARTAMENTO


class SessaoInvalida(Exception):
    pass


def apartamento_da_sessao(tool_context: ToolContext) -> str:
    session_id = tool_context.session.id
    registrado = db.apartamento_da_sessao(session_id)
    no_state = tool_context.state.get(STATE_APARTAMENTO)
    if not registrado or registrado != no_state:
        raise SessaoInvalida("Sessão sem apartamento autenticado.")
    return registrado


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().replace("-", " ").split())


def resolver_area(area: str) -> dict | None:
    """Aceita o id (`salao-de-festas`) ou o nome (`Salão de festas`)."""
    alvo = _normalizar(area)
    for a in db.AREAS.values():
        if alvo in (_normalizar(a["id"]), _normalizar(a["nome"])):
            return a
    for a in db.AREAS.values():  # nomes curtos: "salão", "quadra"
        if alvo and (alvo in _normalizar(a["nome"]) or alvo in _normalizar(a["id"])):
            return a
    return None


def validar_data(data: str) -> str | None:
    try:
        return date.fromisoformat(data.strip()).isoformat()
    except (ValueError, AttributeError):
        return None


def erro(mensagem: str) -> dict:
    return {"status": "erro", "mensagem": mensagem}
