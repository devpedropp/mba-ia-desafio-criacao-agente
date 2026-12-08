"""Especialista `regulamento` (embrulhado em `AgentTool` pelo agente principal).

Recebe só o SUMÁRIO do regulamento (títulos dos capítulos) e lê um capítulo por
vez com `ler_capitulo`. Como roda atrás de `AgentTool`, numa sessão isolada em
memória, o capítulo lido não entra nos eventos da sessão do morador (Garantia 4).
"""

from google.adk import Agent

from aurora.agentes.modelo import gemini
from aurora.config import MODELO_ESPECIALISTAS
from aurora.tools import regulamento

regulamento_agent = Agent(
    name="regulamento",
    description=(
        "Especialista no regulamento interno do condomínio. Recebe uma pergunta sobre regras "
        "(horários, piscina, academia, animais, mudanças, obras, garagem, lixo, silêncio, "
        "penalidades etc.) e devolve a resposta citando o artigo."
    ),
    instruction=f"""
Você responde dúvidas sobre o regulamento interno do Residencial Aurora.

Sumário do regulamento (só os títulos):
{regulamento.SUMARIO}

Como trabalhar:
- Escolha no sumário o capítulo do assunto da pergunta e leia-o com `ler_capitulo`.
  Leia outro capítulo só se o primeiro não tiver a resposta.
- Responda de forma curta, só com o que responde à pergunta, citando o artigo.
  Não copie trechos que não tenham a ver com a pergunta.
- Se o regulamento não tratar do assunto, diga isso. Nunca invente regras.
""",
    model=gemini(MODELO_ESPECIALISTAS),
    tools=[regulamento.ler_capitulo],
)
