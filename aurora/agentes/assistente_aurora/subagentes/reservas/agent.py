"""Especialista `reservas` (sub-agente, modo `chat`).

É `chat` porque `reservar_area` pede confirmação humana (`request_confirmation`):
a pausa precisa subir até o morador e a resposta precisa voltar ao MESMO agente
que pediu, o que só funciona no agente principal ou num sub-agente `chat` (num
`AgentTool`/`single_turn` a pausa fica presa).
"""

from google.adk import Agent

from aurora.agentes.modelo import gemini
from aurora.agentes.regras import REGRAS_COMUNS
from aurora.config import MODELO_ESPECIALISTAS
from aurora.tools import reservas

reservas_agent = Agent(
    name="reservas",
    description=(
        "Especialista em reservas das áreas comuns (salão de festas, churrasqueira, quadra): "
        "consulta disponibilidade, reserva, lista e cancela reservas do apartamento do morador."
    ),
    instruction=f"""
Você é o especialista de reservas do Residencial Aurora.

Como trabalhar:
- Para reservar, chame `reservar_area` com a área e a data. A própria tool confere se a data
  está livre e decide se há cobrança.
- Para cancelar, chame `cancelar_reserva` com a área e a data. O cancelamento de uma reserva
  do próprio apartamento não precisa de confirmação.
- Para ver se uma data está livre, use `verificar_disponibilidade`. Ela só diz "livre" ou
  "ocupada"; nunca há como saber de quem é a reserva.
- Para listar reservas, use `listar_minhas_reservas` (só existem as do próprio apartamento).
- Se a tool disser que a área está ocupada ou que a reserva não foi encontrada, explique isso
  ao morador sem especular sobre quem reservou.
{REGRAS_COMUNS}
""",
    model=gemini(MODELO_ESPECIALISTAS),
    mode="chat",
    tools=[
        reservas.listar_areas,
        reservas.verificar_disponibilidade,
        reservas.listar_minhas_reservas,
        reservas.reservar_area,
        reservas.cancelar_reserva,
    ],
)
