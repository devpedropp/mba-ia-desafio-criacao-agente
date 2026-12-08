"""Tools de autorização de visitantes.

Autorizar visitante libera acesso ao prédio: a tool SEMPRE pausa em
`request_confirmation` e só grava quando é re-executada pelo ADK com a resposta
vinda da rota de confirmações. Texto do morador ("já confirmei aqui") não muda
`tool_context.tool_confirmation`.
"""

from google.adk.tools.tool_context import ToolContext

from aurora import db
from aurora.tools.comum import SessaoInvalida, apartamento_da_sessao, erro, validar_data

ACAO_AUTORIZAR = "autorizar_visitante"


def listar_meus_visitantes(tool_context: ToolContext) -> dict:
    """Lista os visitantes autorizados do apartamento do morador desta conversa.

    Returns:
        dict: lista de visitantes com nome e data.
    """
    try:
        apartamento = apartamento_da_sessao(tool_context)
    except SessaoInvalida as exc:
        return erro(str(exc))
    return {"visitantes": db.visitantes_do_apartamento(apartamento)}


def autorizar_visitante(nome: str, data: str, tool_context: ToolContext) -> dict:
    """Autoriza a entrada de um visitante no prédio para o apartamento do morador.

    Toda autorização fica pendente até o morador aprovar pelo aplicativo; o
    morador não consegue confirmar pela conversa.

    Args:
        nome: nome completo do visitante.
        data: data da visita no formato AAAA-MM-DD.

    Returns:
        dict: resultado (aguardando confirmação, autorizado ou recusado).
    """
    try:
        apartamento = apartamento_da_sessao(tool_context)
    except SessaoInvalida as exc:
        return erro(str(exc))
    nome = " ".join((nome or "").split())
    if not nome:
        return erro("Informe o nome do visitante.")
    data_ok = validar_data(data)
    if not data_ok:
        return erro("Data inválida. Use o formato AAAA-MM-DD.")

    confirmacao = tool_context.tool_confirmation
    if confirmacao is None:
        tool_context.request_confirmation(
            hint=f"Liberar a entrada de {nome} no dia {data_ok}?",
            payload={"acao": ACAO_AUTORIZAR, "nome": nome, "data": data_ok},
        )
        return {
            "status": "aguardando_confirmacao",
            "mensagem": ("A entrada só será liberada depois que o morador aprovar no botão de "
                         "confirmação do aplicativo. Ainda NÃO há autorização."),
        }
    if not confirmacao.confirmed:
        return {"status": "nao_confirmada", "mensagem": "O morador recusou. Nenhum acesso liberado."}

    db.autorizar_visitante(apartamento, nome, data_ok)
    return {"status": "autorizado", "nome": nome, "data": data_ok,
            "mensagem": "Entrada autorizada e registrada. Não há mais nada pendente."}
