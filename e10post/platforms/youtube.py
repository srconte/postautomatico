"""YouTube Shorts - FASE 2 (estrutura pronta).

Para ativar: criar projeto no Google Cloud, habilitar YouTube Data API v3,
gerar credenciais OAuth (arquivo client_secret.json) e implementar o upload
com `videos.insert` (vídeo vertical até 3 min + #Shorts no título).
"""
from __future__ import annotations

from pathlib import Path

from .base import Plataforma, ResultadoPublicacao


class YouTube(Plataforma):
    nome = "youtube"
    formatos = ("short",)

    def publicar(self, formato: str, midias: list[Path], legenda: str) -> ResultadoPublicacao:
        raise NotImplementedError("YouTube Shorts será ativado na fase 2.")
