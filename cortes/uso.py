"""Registro do uso das IAs: quanto custou e se deu erro. Nunca derruba o trabalho principal."""
from __future__ import annotations

import logging
from datetime import timedelta

from . import db

log = logging.getLogger(__name__)

# Preço por milhão de tokens (entrada, saída), em dólares
PRECOS_CLAUDE = {"haiku": (0.10, 0.50), "sonnet": (2.0, 10.0), "opus": (4.0, 20.0), "fable": (8.0, 40.0)}
PRECO_TRANSCRICAO_MINUTO = 0.006  # OpenAI whisper-1
NOMES = {"claude": "Claude (escolhe os cortes e escreve)", "gemini": "Gemini (reserva e tendências)",
         "openai": "OpenAI (transcrição da fala)", "narrador": "Narrador (voz do Gemini)"}


def custo_claude(modelo: str, entrada: int, saida: int, cache_leitura: int = 0, cache_escrita: int = 0) -> float:
    pin, pout = next((p for f, p in PRECOS_CLAUDE.items() if f in modelo.lower()), PRECOS_CLAUDE["sonnet"])
    return (entrada * pin + cache_leitura * pin * 0.1 + cache_escrita * pin * 1.25 + saida * pout) / 1e6


def registrar(provedor: str, modelo: str = "", tarefa: str = "", entrada: int = 0, saida: int = 0,
              custo: float = 0.0, ok: bool = True, erro: str = "") -> None:
    try:
        with db.conexao() as con:
            con.execute("INSERT INTO uso_ia (quando,provedor,modelo,tarefa,entrada,saida,custo_usd,ok,erro) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (db.agora().isoformat(), provedor, modelo, tarefa, int(entrada or 0), int(saida or 0),
                         round(float(custo or 0), 6), int(ok), (erro or "")[:500]))
    except Exception as e:  # noqa: BLE001
        log.warning("Não consegui registrar o uso da IA: %s", e)


def resumo() -> dict:
    """Custo dos últimos 30 dias e a situação de cada IA."""
    desde = (db.agora() - timedelta(days=30)).isoformat()
    with db.conexao() as con:
        linhas = [dict(r) for r in con.execute("SELECT * FROM uso_ia WHERE quando>=? ORDER BY id", (desde,))]
    ias = []
    for p, nome in NOMES.items():
        minhas = [r for r in linhas if r["provedor"] == p]
        if minhas:
            ias.append({"nome": nome, "chamadas": len(minhas), "custo": sum(r["custo_usd"] for r in minhas),
                        "ok": bool(minhas[-1]["ok"]), "erro": minhas[-1]["erro"], "quando": minhas[-1]["quando"]})
    return {"total": sum(r["custo_usd"] for r in linhas), "ias": ias}
