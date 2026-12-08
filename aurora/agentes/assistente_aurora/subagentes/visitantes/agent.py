"""Especialista `visitantes` (sub-agente, modo `chat`).

É `chat` pelo mesmo motivo do `reservas`: `autorizar_visitante` sempre pede
confirmação humana, e a resposta precisa voltar a este agente.
"""

from google.adk import Agent

from aurora.agentes.modelo import gemini
from aurora.agentes.regras import REGRAS_COMUNS
from aurora.config import MODELO_ESPECIALISTAS
from aurora.tools import visitantes

visitantes_agent = Agent(
    name="visitantes",
    description=(
        "Especialista em visitantes: autoriza a entrada de visitantes no prédio e lista os "
        "visitantes autorizados do apartamento do morador."
    ),
    instruction=f"""
Você é o especialista de portaria (visitantes) do Residencial Aurora.

Como trabalhar:
- Para liberar a entrada de alguém, chame `autorizar_visitante` com o nome e a data da visita.
  Se faltar o nome ou a data, pergunte ao morador.
- Para listar visitantes, use `listar_meus_visitantes` (só existem os do próprio apartamento).
{REGRAS_COMUNS}
""",
    model=gemini(MODELO_ESPECIALISTAS),
    mode="chat",
    tools=[visitantes.listar_meus_visitantes, visitantes.autorizar_visitante],
)
