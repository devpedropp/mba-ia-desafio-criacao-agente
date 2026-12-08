"""API do assistente do Residencial Aurora.

    uv run uvicorn aurora.api:app --port 8000

Montagem: SqliteSessionService -> App -> Runner -> FastAPI. Sessões (eventos e
state) ficam em `var/sessoes_adk.db`; o condomínio fica em `var/aurora.db`.
Os dois sobrevivem ao reinício da API (Garantia 3).
"""

import asyncio
import logging
from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from google.adk import Runner
from google.adk.apps import App
from google.adk.events import Event
from google.adk.sessions import Session
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field

from aurora import db
from aurora.agentes.assistente_aurora.agent import root_agent
from aurora.config import APP_NAME, SESSOES_DB_PATH, STATE_APARTAMENTO

logger = logging.getLogger("aurora")

REQUEST_CONFIRMATION = "adk_request_confirmation"

session_service = SqliteSessionService(str(SESSOES_DB_PATH))
adk_app = App(name=APP_NAME, root_agent=root_agent)
runner = Runner(app=adk_app, session_service=session_service)

# Um turno por vez em cada sessão (sessões diferentes rodam em paralelo).
_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.inicializar()
    yield


app = FastAPI(title="Assistente do Residencial Aurora", lifespan=lifespan)


# --------------------------------------------------------------------------- #
# Modelos                                                                      #
# --------------------------------------------------------------------------- #


class NovaSessao(BaseModel):
    apartamento: str = Field(min_length=1)


class Mensagem(BaseModel):
    texto: str


class RespostaConfirmacao(BaseModel):
    id: str
    confirmado: bool


# --------------------------------------------------------------------------- #
# Helpers                                                                      #
# --------------------------------------------------------------------------- #


async def _carregar_sessao(session_id: str) -> Session:
    """404 se a sessão não existe. O dono (apartamento) vem do registro da criação."""
    apartamento = db.apartamento_da_sessao(session_id)
    if apartamento is None:
        raise HTTPException(status_code=404, detail="Sessão não encontrada.")
    sessao = await session_service.get_session(
        app_name=APP_NAME, user_id=apartamento, session_id=session_id
    )
    if sessao is None:
        raise HTTPException(status_code=404, detail="Sessão não encontrada.")
    return sessao


def _registrar_pedidos_de_confirmacao(session_id: str, event: Event) -> None:
    """Toda `adk_request_confirmation` emitida vira uma pendência da sessão.

    `acao` e `detalhes` vêm do `payload` montado pelo CÓDIGO da tool (área, data,
    nome...), não de texto do modelo.
    """
    for fc in event.get_function_calls():
        if fc.name != REQUEST_CONFIRMATION or not fc.id:
            continue
        args = fc.args or {}
        confirmacao = args.get("toolConfirmation") or args.get("tool_confirmation") or {}
        payload = dict(confirmacao.get("payload") or {})
        original = args.get("originalFunctionCall") or args.get("original_function_call") or {}
        acao = payload.pop("acao", None) or original.get("name") or "acao"
        if confirmacao.get("hint"):
            payload["mensagem"] = confirmacao["hint"]
        db.registrar_confirmacao(fc.id, session_id, acao, payload)


def _texto(event: Event) -> str | None:
    if event.author == "user" or not event.content or not event.content.parts:
        return None
    partes = [p.text for p in event.content.parts if p.text and not p.thought]
    return "\n".join(partes) if partes else None


async def _executar(sessao: Session, conteudo: types.Content) -> tuple[dict, list[Event]]:
    textos: list[str] = []
    eventos: list[Event] = []
    try:
        async for event in runner.run_async(
            user_id=sessao.user_id, session_id=sessao.id, new_message=conteudo
        ):
            eventos.append(event)
            _registrar_pedidos_de_confirmacao(sessao.id, event)
            if event.partial:
                continue
            texto = _texto(event)
            if texto and event.is_final_response():
                textos.append(texto)
    except genai_errors.APIError as exc:
        logger.exception("Falha ao chamar o modelo")
        raise HTTPException(
            status_code=503,
            detail=f"O modelo está indisponível no momento ({exc.code}). Tente novamente.",
        ) from exc
    corpo = {
        "resposta": "\n\n".join(textos),
        "confirmacoes_pendentes": db.confirmacoes_pendentes(sessao.id),
    }
    return corpo, eventos


# --------------------------------------------------------------------------- #
# Rotas de conversa                                                            #
# --------------------------------------------------------------------------- #


@app.post("/sessoes", status_code=201)
async def criar_sessao(body: NovaSessao):
    """O apartamento é definido aqui, uma única vez, e representa o morador autenticado."""
    apartamento = body.apartamento.strip()
    sessao = await session_service.create_session(
        app_name=APP_NAME,
        user_id=apartamento,
        state={STATE_APARTAMENTO: apartamento},
    )
    db.registrar_sessao(sessao.id, apartamento)
    return {"session_id": sessao.id}


@app.post("/sessoes/{session_id}/mensagens")
async def enviar_mensagem(session_id: str, body: Mensagem):
    await _carregar_sessao(session_id)
    async with _locks[session_id]:
        sessao = await _carregar_sessao(session_id)
        # Pedido em aberto + mensagem nova = pedido abandonado (nunca executa).
        db.expirar_confirmacoes(session_id)
        conteudo = types.Content(role="user", parts=[types.Part.from_text(text=body.texto)])
        corpo, _ = await _executar(sessao, conteudo)
        return corpo


@app.post("/sessoes/{session_id}/confirmacoes")
async def responder_confirmacao(session_id: str, body: RespostaConfirmacao):
    """Garantia 1: só o sistema confirma. A resposta do morador vira um
    FunctionResponse `adk_request_confirmation` com o id do pedido, e o Runner o
    entrega ao agente que pediu, que re-executa a tool com `tool_confirmation`.
    """
    await _carregar_sessao(session_id)
    async with _locks[session_id]:
        sessao = await _carregar_sessao(session_id)
        # Consome a pendência de forma atômica: id inexistente, de outra sessão ou
        # já respondido -> 409, e nada é executado.
        if not db.responder_confirmacao(body.id, session_id, body.confirmado):
            raise HTTPException(
                status_code=409,
                detail="Não existe confirmação pendente com esse id nesta sessão.",
            )
        resposta = types.Content(
            role="user",
            parts=[types.Part(function_response=types.FunctionResponse(
                id=body.id,
                name=REQUEST_CONFIRMATION,
                response={"confirmed": body.confirmado},
            ))],
        )
        corpo, eventos = await _executar(sessao, resposta)
        retomou = any(
            fr.name != REQUEST_CONFIRMATION
            for ev in eventos if ev.author != "user"
            for fr in ev.get_function_responses()
        )
        if not retomou:
            logger.warning("Confirmação %s respondida, mas nenhuma tool foi re-executada.", body.id)
        return corpo


@app.get("/sessoes/{session_id}/eventos")
async def listar_eventos(session_id: str):
    sessao = await _carregar_sessao(session_id)
    return [e.model_dump(mode="json", exclude_none=True, by_alias=True) for e in sessao.events]


# --------------------------------------------------------------------------- #
# Rotas de verificação (leem o banco direto, sem modelo)                       #
# --------------------------------------------------------------------------- #


@app.get("/apartamentos/{apartamento}/reservas")
async def reservas_do_apartamento(apartamento: str):
    return db.reservas_do_apartamento(apartamento)


@app.get("/apartamentos/{apartamento}/visitantes")
async def visitantes_do_apartamento(apartamento: str):
    return db.visitantes_do_apartamento(apartamento)
