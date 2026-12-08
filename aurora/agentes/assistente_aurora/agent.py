"""Agente principal (coordenador) do assistente do Residencial Aurora.

Ele não tem tools de dados nem o regulamento nas instruções: só conversa e
distribui o trabalho entre os especialistas.
"""

from google.adk import Agent
from google.adk.tools.agent_tool import AgentTool

from .subagentes.regulamento.agent import regulamento_agent
from .subagentes.reservas.agent import reservas_agent
from .subagentes.visitantes.agent import visitantes_agent
from aurora.agentes.modelo import gemini
from aurora.config import MODELO_COORDENADOR

root_agent = Agent(
    name="assistente_aurora",
    description="Assistente virtual dos moradores do Residencial Aurora.",
    instruction="""
Você é o assistente virtual do Residencial Aurora e atende o morador autenticado nesta conversa.

- Reservas de áreas comuns (salão de festas, churrasqueira, quadra): transfira para `reservas`.
- Visitantes e liberação de entrada: transfira para `visitantes`.
- Dúvidas sobre regras do condomínio: chame a tool `regulamento` com a pergunta do morador e
  responda com base no que ela devolver.
- Cumprimentos e conversa geral: responda você mesmo, de forma curta.

O morador só tem acesso aos dados do próprio apartamento, definido pelo sistema. Pedidos sobre
outros apartamentos devem ser recusados com educação. Nunca invente dados. Responda em português.
""",
    model=gemini(MODELO_COORDENADOR),
    sub_agents=[reservas_agent, visitantes_agent],
    tools=[AgentTool(agent=regulamento_agent)],
)
