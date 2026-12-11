from .base import Plataforma, ResultadoPublicacao
from .instagram import Instagram
from .tiktok import TikTok
from .youtube import YouTube

REGISTRO: dict[str, type[Plataforma]] = {"instagram": Instagram, "youtube": YouTube, "tiktok": TikTok}


def obter(nome: str) -> Plataforma:
    return REGISTRO[nome]()
