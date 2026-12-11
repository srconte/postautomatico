"""TikTok - FASE 3 (estrutura pronta).

Para ativar: criar app em developers.tiktok.com, pedir o escopo
`video.publish` (Content Posting API) e passar pela auditoria do app.
Antes da auditoria os vídeos só podem ser postados como privados.
"""
from __future__ import annotations

from pathlib import Path

from .base import Plataforma, ResultadoPublicacao


class TikTok(Plataforma):
    nome = "tiktok"
    formatos = ("video",)

    def publicar(self, formato: str, midias: list[Path], legenda: str) -> ResultadoPublicacao:
        raise NotImplementedError("TikTok será ativado na fase 3.")
