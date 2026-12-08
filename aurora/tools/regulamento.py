"""Consulta ao regulamento interno, um capítulo por vez.

Garantia 4: o texto nunca é carregado inteiro. O especialista de regulamento
recebe só o SUMÁRIO (títulos dos capítulos) e lê, via tool, apenas o capítulo do
assunto perguntado. E como ele roda atrás de `AgentTool` (sessão isolada em
memória), nem esse capítulo entra nos eventos da sessão do morador: lá só fica a
resposta final do especialista.
"""

import re

from aurora.config import DADOS_DIR

_TEXTO = (DADOS_DIR / "regulamento.md").read_text(encoding="utf-8")
_CABECALHO = re.compile(r"^## (Capítulo ([IVXLC]+): .+)$", re.MULTILINE)


def _capitulos() -> list[dict]:
    marcas = list(_CABECALHO.finditer(_TEXTO))
    capitulos = []
    for i, m in enumerate(marcas):
        fim = marcas[i + 1].start() if i + 1 < len(marcas) else len(_TEXTO)
        capitulos.append({"numero": i + 1, "titulo": m.group(1), "texto": _TEXTO[m.start():fim].strip()})
    return capitulos


CAPITULOS = _capitulos()
SUMARIO = "\n".join(f"{c['numero']}. {c['titulo']}" for c in CAPITULOS)


def ler_capitulo(numero: int) -> dict:
    """Lê o texto integral de UM capítulo do regulamento interno.

    Args:
        numero: número do capítulo no sumário (1 a 14).

    Returns:
        dict: título e texto do capítulo.
    """
    for c in CAPITULOS:
        if c["numero"] == int(numero):
            return {"titulo": c["titulo"], "texto": c["texto"]}
    return {"status": "erro", "mensagem": f"Capítulo inexistente. Sumário:\n{SUMARIO}"}
