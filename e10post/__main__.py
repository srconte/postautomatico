"""Linha de comando:  python -m e10post <comando>

  servidor              sobe painel web + agendador diário (uso na VPS)
  gerar [AAAA-MM-DD]    gera o conteúdo de um dia (padrão: hoje, incluindo horários passados)
  tendencias            roda o Caçador de Tendências
  publicar              publica agora o que está aprovado e no horário
  fila                  lista os posts
  testar-instagram      confere se o token/conta do Instagram estão OK
"""
from __future__ import annotations

import logging
import sys
from datetime import date


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("apscheduler").setLevel(logging.WARNING)
    args = sys.argv[1:] or ["ajuda"]
    cmd = args[0]
    if cmd == "servidor":
        import os
        import uvicorn
        uvicorn.run("e10post.web:app", host="0.0.0.0", port=int(os.getenv("PORTA", "8000")))
    elif cmd == "gerar":
        from .orquestrador import gerar_dia
        dia = date.fromisoformat(args[1]) if len(args) > 1 else None
        for p in gerar_dia(dia, incluir_passados=True):
            print(f"#{p.id} {p.agendado_para[11:16]} {p.formato:9} {p.status:22} {p.titulo}")
    elif cmd == "tendencias":
        from .agents.cacador import cacar
        for t in cacar():
            print(f"- {t.titulo}\n  {t.url}\n  ideia: {t.ideia_e10}")
    elif cmd == "publicar":
        from .agents.publicador import publicar_pendentes
        for p in publicar_pendentes():
            print(f"#{p.id} {p.status} {p.link or p.erro}")
    elif cmd == "fila":
        from . import db
        for p in db.listar():
            print(f"#{p.id} {p.agendado_para[:16]} {p.formato:9} {p.status:22} {p.titulo}")
    elif cmd == "testar-instagram":
        from .platforms.instagram import Instagram
        ig = Instagram()
        print(ig._req("GET", ig.user, fields="username,followers_count,media_count"))
        print(ig.limite_publicacao())
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
