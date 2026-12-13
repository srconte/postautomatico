"""Progresso das tarefas demoradas (produção do dia, vídeos), para a barra no painel."""
from __future__ import annotations

import threading
import time

_trava = threading.Lock()
_estado: dict = {}


def iniciar(titulo: str, total: int) -> None:
    with _trava:
        _estado.clear()
        _estado.update(titulo=titulo, total=max(1, total), feitos=0, etapa="Começando…", detalhe="",
                       inicio=time.time(), ativo=True, sub=0.0)


def etapa(texto: str, feitos: int | None = None) -> None:
    with _trava:
        if not _estado:
            return
        _estado["etapa"] = texto
        _estado["detalhe"] = ""
        _estado["sub"] = 0.0
        if feitos is not None:
            _estado["feitos"] = feitos


def detalhe(texto: str, fracao: float | None = None) -> None:
    """Passos dentro de um item (ex.: 'animando cena 3 de 8'). fracao = quanto do item já foi (0..1)."""
    with _trava:
        if not _estado:
            return
        _estado["detalhe"] = texto
        if fracao is not None:
            _estado["sub"] = max(0.0, min(1.0, fracao))


def terminar(resumo: str = "") -> None:
    with _trava:
        if _estado:
            _estado.update(ativo=False, feitos=_estado.get("total", 1), etapa=resumo or "Pronto!", detalhe="",
                           fim=time.time())


def ler() -> dict:
    with _trava:
        e = dict(_estado)
    if not e:
        return {"ativo": False}
    pct = (e["feitos"] + (e.get("sub", 0) if e["ativo"] else 0)) / e["total"]
    e["porcentagem"] = int(round(100 * min(1.0, pct)))
    e["segundos"] = int((e.get("fim") or time.time()) - e["inicio"])
    if e["ativo"] and pct > 0.05:
        e["faltam"] = int(e["segundos"] / pct * (1 - pct))
    return e
