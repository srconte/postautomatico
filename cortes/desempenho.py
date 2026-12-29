"""Mede os Shorts publicados e ensina a IA com o que deu certo NO SEU canal."""
from __future__ import annotations

import logging
from datetime import timedelta

from . import db, youtube

log = logging.getLogger(__name__)


def publicados() -> list[db.Corte]:
    return [c for c in db.cortes(db.PUBLICADO, limite=1000) if c.id_externo and not c.simulado]


def atualizar(yt: youtube.YouTube | None = None) -> int:
    """Views, likes e comentários dos últimos 60 dias (1 unidade de cota a cada 50 vídeos)."""
    desde = (db.agora() - timedelta(days=60)).isoformat()
    lista = [c for c in publicados() if c.publicado_em >= desde]
    if not lista:
        return 0
    numeros = (yt or youtube.YouTube()).numeros([c.id_externo for c in lista])
    for c in lista:
        if n := numeros.get(c.id_externo):
            atual = db.corte(c.id)  # relê: você pode ter mexido nele enquanto o YouTube respondia
            if atual:
                atual.views, atual.likes, atual.comentarios = n["views"], n["likes"], n["comentarios"]
                if n["situacao"] == "processed":  # só confirma quando o YouTube terminou de receber o vídeo
                    atual.privacidade = n["privacidade"]
                elif n["situacao"] in ("rejected", "failed"):
                    atual.erro = f"O YouTube recusou este vídeo depois do envio ({n['recusa'] or n['situacao']}). Veja no YouTube Studio."
                db.salvar(atual)
    return len(numeros)


def aprendizado() -> str:
    """Resumo para a IA: os campeões e os fracos do canal (só com 2 dias ou mais no ar, para comparar justo)."""
    ate = (db.agora() - timedelta(days=2)).isoformat()
    lista = sorted((c for c in publicados() if c.publicado_em <= ate and c.views), key=lambda c: -c.views)
    if len(lista) < 5:
        return ""

    def linha(c):
        return f"- {c.views} views | {c.jogo_nome or 'Roblox'} | {c.duracao:.0f} s | gancho: {c.gancho} | título: {c.titulo}"
    return ("O QUE JÁ ACONTECEU NESTE CANAL (faça mais do que deu certo, sem copiar)\nMais vistos:\n"
            + "\n".join(map(linha, lista[:5])) + "\nMenos vistos:\n" + "\n".join(map(linha, lista[5:][-3:])))


def por_horario() -> list[dict]:
    """Média de views por horário de publicação: mostra qual vaga rende mais."""
    grupos: dict[str, list[int]] = {}
    for c in publicados():
        grupos.setdefault(c.publicado_em[11:13] + "h", []).append(c.views)
    return sorted(({"hora": h, "media": round(sum(v) / len(v)), "qtd": len(v)} for h, v in grupos.items()),
                  key=lambda x: -x["media"])


def presos_no_privado() -> int:
    """Você mandou público e o YouTube travou em privado (app do Google sem auditoria)."""
    from .config import settings
    if settings().youtube_privacidade != "public":
        return 0
    return sum(c.privacidade == "private" for c in publicados())
