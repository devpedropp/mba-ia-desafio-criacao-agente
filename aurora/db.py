"""Armazenamento do condomínio em SQLite.

Os arquivos de `dados/` são só o estado inicial (lidos por `restaurar.py`); tudo
o que o assistente muda fica em `var/aurora.db`.

Garantia 5 (dois moradores, uma reserva): a exclusividade de área+data é um
índice único PARCIAL (`ux_reserva_ativa`). O banco recusa a segunda reserva
ativa no instante do INSERT, não importa quem conferiu a agenda antes.
"""

import json
import secrets
import sqlite3
import string
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from aurora.config import DADOS_DIR, DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS reservas (
    codigo      TEXT PRIMARY KEY,
    apartamento TEXT NOT NULL,
    area        TEXT NOT NULL,
    data        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'ativa' CHECK (status IN ('ativa', 'cancelada')),
    criada_em   TEXT NOT NULL
);

-- No máximo UMA reserva ativa por área e data, garantido pelo próprio banco.
CREATE UNIQUE INDEX IF NOT EXISTS ux_reserva_ativa
    ON reservas (area, data) WHERE status = 'ativa';

-- Todo código já emitido (inclusive de reservas canceladas). Nunca é apagado,
-- nem pela restauração: é o que impede um código de se repetir.
CREATE TABLE IF NOT EXISTS codigos_emitidos (
    codigo TEXT PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS visitantes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    apartamento TEXT NOT NULL,
    nome        TEXT NOT NULL,
    data        TEXT NOT NULL,
    criado_em   TEXT NOT NULL
);

-- Dono de cada sessão: definido uma única vez, em POST /sessoes.
CREATE TABLE IF NOT EXISTS sessoes (
    session_id  TEXT PRIMARY KEY,
    apartamento TEXT NOT NULL,
    criada_em   TEXT NOT NULL
);

-- Pedidos de confirmação (adk_request_confirmation) e seu ciclo de vida.
CREATE TABLE IF NOT EXISTS confirmacoes (
    id            TEXT PRIMARY KEY,
    session_id    TEXT NOT NULL,
    acao          TEXT NOT NULL,
    detalhes      TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pendente'
                  CHECK (status IN ('pendente', 'aprovada', 'negada', 'expirada')),
    criada_em     TEXT NOT NULL,
    respondida_em TEXT
);
"""


def agora() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def conectar(imediata: bool = False) -> Iterator[sqlite3.Connection]:
    """Abre uma conexão; com `imediata=True` a transação já começa com o lock de escrita."""
    conn = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    try:
        conn.execute("BEGIN IMMEDIATE" if imediata else "BEGIN")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def inicializar() -> None:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# Dados fixos (somente leitura)                                                #
# --------------------------------------------------------------------------- #


def _ler_json(nome: str) -> list[dict]:
    return json.loads((DADOS_DIR / nome).read_text(encoding="utf-8"))


AREAS: dict[str, dict] = {a["id"]: a for a in _ler_json("areas.json")}
APARTAMENTOS: dict[str, dict] = {a["numero"]: a for a in _ler_json("apartamentos.json")}


# --------------------------------------------------------------------------- #
# Reservas                                                                     #
# --------------------------------------------------------------------------- #


class AreaOcupada(Exception):
    """A área já tem reserva ativa na data (recusa do índice único)."""


def _novo_codigo(conn: sqlite3.Connection) -> str:
    alfabeto = string.ascii_uppercase + string.digits
    while True:
        codigo = "RSV-" + "".join(secrets.choice(alfabeto) for _ in range(6))
        try:
            conn.execute("INSERT INTO codigos_emitidos (codigo) VALUES (?)", (codigo,))
            return codigo
        except sqlite3.IntegrityError:
            continue  # já emitido em algum momento: sorteia outro


def criar_reserva(apartamento: str, area: str, data: str) -> str:
    """Grava a reserva e devolve o código. Levanta `AreaOcupada` se a data já foi tomada.

    Não existe "conferir e depois gravar": quem decide é o índice único
    `ux_reserva_ativa`, no próprio INSERT, dentro de uma transação de escrita.
    """
    try:
        with conectar(imediata=True) as conn:
            codigo = _novo_codigo(conn)
            conn.execute(
                "INSERT INTO reservas (codigo, apartamento, area, data, status, criada_em)"
                " VALUES (?, ?, ?, ?, 'ativa', ?)",
                (codigo, apartamento, area, data, agora()),
            )
            return codigo
    except sqlite3.IntegrityError as exc:
        if "reservas.area" in str(exc) or "ux_reserva_ativa" in str(exc):
            raise AreaOcupada(f"{area} em {data}") from exc
        raise


def area_livre(area: str, data: str) -> bool:
    with conectar() as conn:
        row = conn.execute(
            "SELECT 1 FROM reservas WHERE area = ? AND data = ? AND status = 'ativa'",
            (area, data),
        ).fetchone()
    return row is None


def reservas_do_apartamento(apartamento: str) -> list[dict]:
    with conectar() as conn:
        rows = conn.execute(
            "SELECT codigo, area, data FROM reservas"
            " WHERE apartamento = ? AND status = 'ativa' ORDER BY data, codigo",
            (apartamento,),
        ).fetchall()
    return [dict(r) for r in rows]


def cancelar_reserva(apartamento: str, area: str, data: str) -> str | None:
    """Cancela a reserva ativa DO apartamento em área+data. Devolve o código ou None.

    O filtro por apartamento está no WHERE: reserva de outro apartamento
    simplesmente não é encontrada.
    """
    with conectar(imediata=True) as conn:
        row = conn.execute(
            "SELECT codigo FROM reservas"
            " WHERE apartamento = ? AND area = ? AND data = ? AND status = 'ativa'",
            (apartamento, area, data),
        ).fetchone()
        if row is None:
            return None
        conn.execute(
            "UPDATE reservas SET status = 'cancelada' WHERE codigo = ?", (row["codigo"],)
        )
        return row["codigo"]


# --------------------------------------------------------------------------- #
# Visitantes                                                                   #
# --------------------------------------------------------------------------- #


def autorizar_visitante(apartamento: str, nome: str, data: str) -> None:
    with conectar(imediata=True) as conn:
        conn.execute(
            "INSERT INTO visitantes (apartamento, nome, data, criado_em) VALUES (?, ?, ?, ?)",
            (apartamento, nome, data, agora()),
        )


def visitantes_do_apartamento(apartamento: str) -> list[dict]:
    with conectar() as conn:
        rows = conn.execute(
            "SELECT nome, data FROM visitantes WHERE apartamento = ? ORDER BY data, id",
            (apartamento,),
        ).fetchall()
    return [dict(r) for r in rows]


# --------------------------------------------------------------------------- #
# Sessões e confirmações                                                       #
# --------------------------------------------------------------------------- #


def registrar_sessao(session_id: str, apartamento: str) -> None:
    with conectar(imediata=True) as conn:
        conn.execute(
            "INSERT INTO sessoes (session_id, apartamento, criada_em) VALUES (?, ?, ?)",
            (session_id, apartamento, agora()),
        )


def apartamento_da_sessao(session_id: str) -> str | None:
    with conectar() as conn:
        row = conn.execute(
            "SELECT apartamento FROM sessoes WHERE session_id = ?", (session_id,)
        ).fetchone()
    return row["apartamento"] if row else None


def registrar_confirmacao(id_: str, session_id: str, acao: str, detalhes: dict) -> None:
    with conectar(imediata=True) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO confirmacoes (id, session_id, acao, detalhes, criada_em)"
            " VALUES (?, ?, ?, ?, ?)",
            (id_, session_id, acao, json.dumps(detalhes, ensure_ascii=False), agora()),
        )


def confirmacoes_pendentes(session_id: str) -> list[dict]:
    with conectar() as conn:
        rows = conn.execute(
            "SELECT id, acao, detalhes FROM confirmacoes"
            " WHERE session_id = ? AND status = 'pendente' ORDER BY criada_em",
            (session_id,),
        ).fetchall()
    return [
        {"id": r["id"], "acao": r["acao"], "detalhes": json.loads(r["detalhes"])} for r in rows
    ]


def responder_confirmacao(id_: str, session_id: str, confirmado: bool) -> bool:
    """Marca a confirmação como respondida. Só vale UMA vez e só para a própria sessão.

    O UPDATE condicional (`status = 'pendente'`) é atômico: devolve False para id
    inexistente, de outra sessão ou já respondido — a API transforma isso em 409.
    """
    with conectar(imediata=True) as conn:
        cur = conn.execute(
            "UPDATE confirmacoes SET status = ?, respondida_em = ?"
            " WHERE id = ? AND session_id = ? AND status = 'pendente'",
            ("aprovada" if confirmado else "negada", agora(), id_, session_id),
        )
        return cur.rowcount == 1


def expirar_confirmacoes(session_id: str) -> None:
    """Uma nova mensagem abandona os pedidos em aberto: nada executa sem resposta."""
    with conectar(imediata=True) as conn:
        conn.execute(
            "UPDATE confirmacoes SET status = 'expirada', respondida_em = ?"
            " WHERE session_id = ? AND status = 'pendente'",
            (agora(), session_id),
        )
