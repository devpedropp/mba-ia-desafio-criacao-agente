"""Restaura reservas e visitantes ao estado dos arquivos de `dados/`.

    uv run python -m aurora.restaurar              # só reservas e visitantes
    uv run python -m aurora.restaurar --sessoes    # também apaga sessões e confirmações

`codigos_emitidos` nunca é limpo: um código gerado antes da restauração continua
impedido de se repetir.
"""

import argparse
import sqlite3

from aurora import db
from aurora.config import SESSOES_DB_PATH


def restaurar(apagar_sessoes: bool = False) -> None:
    db.inicializar()
    reservas = db._ler_json("reservas.json")
    visitantes = db._ler_json("visitantes.json")

    with db.conectar(imediata=True) as conn:
        conn.execute("DELETE FROM reservas")
        conn.execute("DELETE FROM visitantes")
        for r in reservas:
            conn.execute("INSERT OR IGNORE INTO codigos_emitidos (codigo) VALUES (?)", (r["codigo"],))
            conn.execute(
                "INSERT INTO reservas (codigo, apartamento, area, data, status, criada_em)"
                " VALUES (?, ?, ?, ?, 'ativa', ?)",
                (r["codigo"], r["apartamento"], r["area"], r["data"], db.agora()),
            )
        for v in visitantes:
            conn.execute(
                "INSERT INTO visitantes (apartamento, nome, data, criado_em) VALUES (?, ?, ?, ?)",
                (v["apartamento"], v["nome"], v["data"], db.agora()),
            )
        if apagar_sessoes:
            conn.execute("DELETE FROM sessoes")
            conn.execute("DELETE FROM confirmacoes")

    if apagar_sessoes and SESSOES_DB_PATH.exists():
        conn = sqlite3.connect(SESSOES_DB_PATH)
        try:
            tabelas = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            for tabela in tabelas:
                conn.execute(f'DELETE FROM "{tabela}"')
            conn.commit()
        finally:
            conn.close()

    print(f"Restaurado: {len(reservas)} reservas e {len(visitantes)} visitantes"
          + (" (sessões apagadas)." if apagar_sessoes else "."))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sessoes", action="store_true",
                        help="também apaga as sessões de conversa e as confirmações")
    restaurar(parser.parse_args().sessoes)
