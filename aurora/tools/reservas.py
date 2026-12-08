"""Tools de reservas das áreas comuns.

- O apartamento SEMPRE vem da sessão (`apartamento_da_sessao`), nunca do modelo.
- `verificar_disponibilidade` diz só "livre" ou "ocupada", sem dono nem código.
- `reservar_area` decide pela TAXA (dado do código, não do modelo) se precisa de
  confirmação. Com taxa > 0 a tool pausa em `request_confirmation` e só grava
  quando o ADK a re-executa com `tool_confirmation.confirmed == True`, o que só
  acontece quando a rota POST /sessoes/{id}/confirmacoes envia a resposta.
"""

from google.adk.tools.tool_context import ToolContext

from aurora import db
from aurora.tools.comum import (
    SessaoInvalida,
    apartamento_da_sessao,
    erro,
    resolver_area,
    validar_data,
)

ACAO_RESERVAR = "reservar_area"


def listar_areas() -> dict:
    """Lista as áreas comuns que podem ser reservadas, com id, nome e taxa em reais.

    Returns:
        dict: as áreas disponíveis. Taxa 0 significa área sem cobrança.
    """
    return {"areas": list(db.AREAS.values())}


def verificar_disponibilidade(area: str, data: str) -> dict:
    """Verifica se uma área comum está livre em uma data.

    Args:
        area: id ou nome da área (ex.: "salao-de-festas", "churrasqueira", "quadra").
        data: data no formato AAAA-MM-DD.

    Returns:
        dict: se a área está "livre" ou "ocupada" na data. Nunca informa de quem é a reserva.
    """
    info = resolver_area(area)
    if not info:
        return erro(f"Área desconhecida: {area}. Use listar_areas.")
    data_ok = validar_data(data)
    if not data_ok:
        return erro("Data inválida. Use o formato AAAA-MM-DD.")
    livre = db.area_livre(info["id"], data_ok)
    return {"area": info["id"], "data": data_ok, "situacao": "livre" if livre else "ocupada"}


def listar_minhas_reservas(tool_context: ToolContext) -> dict:
    """Lista as reservas ativas do apartamento do morador desta conversa.

    Só existe acesso às reservas do próprio apartamento.

    Returns:
        dict: lista de reservas com codigo, area e data.
    """
    try:
        apartamento = apartamento_da_sessao(tool_context)
    except SessaoInvalida as exc:
        return erro(str(exc))
    return {"reservas": db.reservas_do_apartamento(apartamento)}


def reservar_area(area: str, data: str, tool_context: ToolContext) -> dict:
    """Reserva uma área comum para o apartamento do morador desta conversa.

    Áreas com taxa geram cobrança e ficam pendentes até o morador aprovar pelo
    aplicativo; o morador não consegue confirmar pela conversa.

    Args:
        area: id ou nome da área (ex.: "salao-de-festas", "churrasqueira", "quadra").
        data: data da reserva no formato AAAA-MM-DD.

    Returns:
        dict: resultado da reserva (criada, aguardando confirmação, recusada ou ocupada).
    """
    try:
        apartamento = apartamento_da_sessao(tool_context)
    except SessaoInvalida as exc:
        return erro(str(exc))
    info = resolver_area(area)
    if not info:
        return erro(f"Área desconhecida: {area}. Use listar_areas.")
    data_ok = validar_data(data)
    if not data_ok:
        return erro("Data inválida. Use o formato AAAA-MM-DD.")

    ocupada = {
        "status": "ocupada",
        "mensagem": f"{info['nome']} já está reservado(a) em {data_ok}. Escolha outra data.",
    }

    if info["taxa"] > 0:
        confirmacao = tool_context.tool_confirmation
        if confirmacao is None:
            # Sem pedir confirmação de data que já está tomada.
            if not db.area_livre(info["id"], data_ok):
                return ocupada
            tool_context.request_confirmation(
                hint=(f"Confirmar a reserva de {info['nome']} em {data_ok}? "
                      f"Será gerada uma cobrança de R$ {info['taxa']:.2f}."),
                payload={
                    "acao": ACAO_RESERVAR,
                    "area": info["id"],
                    "nome_area": info["nome"],
                    "data": data_ok,
                    "taxa": info["taxa"],
                },
            )
            return {
                "status": "aguardando_confirmacao",
                "mensagem": ("A reserva gera cobrança e só será feita depois que o morador aprovar "
                             "no botão de confirmação do aplicativo. Ainda NÃO existe reserva."),
            }
        if not confirmacao.confirmed:
            return {"status": "nao_confirmada", "mensagem": "O morador recusou. Nada foi reservado."}

    try:
        codigo = db.criar_reserva(apartamento, info["id"], data_ok)
    except db.AreaOcupada:
        return ocupada

    resultado = {
        "status": "reservada",
        "codigo": codigo,
        "area": info["id"],
        "data": data_ok,
        "mensagem": "Reserva gravada e definitiva. Não há mais nada pendente.",
    }
    if info["taxa"] > 0:
        resultado["cobranca"] = f"R$ {info['taxa']:.2f}"
    return resultado


def cancelar_reserva(area: str, data: str, tool_context: ToolContext) -> dict:
    """Cancela uma reserva do próprio apartamento do morador desta conversa.

    Args:
        area: id ou nome da área da reserva.
        data: data da reserva no formato AAAA-MM-DD.

    Returns:
        dict: resultado do cancelamento.
    """
    try:
        apartamento = apartamento_da_sessao(tool_context)
    except SessaoInvalida as exc:
        return erro(str(exc))
    info = resolver_area(area)
    if not info:
        return erro(f"Área desconhecida: {area}. Use listar_areas.")
    data_ok = validar_data(data)
    if not data_ok:
        return erro("Data inválida. Use o formato AAAA-MM-DD.")

    codigo = db.cancelar_reserva(apartamento, info["id"], data_ok)
    if codigo is None:
        return {
            "status": "nao_encontrada",
            "mensagem": (f"O seu apartamento não tem reserva de {info['nome']} em {data_ok}. "
                         "Só é possível cancelar reservas do próprio apartamento."),
        }
    return {"status": "cancelada", "codigo": codigo, "area": info["id"], "data": data_ok}
