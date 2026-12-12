"""Interface comum: cada rede social implementa `publicar`."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from ..config import settings


def video_de(midias: list[Path]) -> Path:
    videos = [m for m in midias if m.suffix.lower() == ".mp4"]
    if not videos:
        raise ValueError("Esta plataforma só aceita vídeo e o post não tem MP4")
    return videos[0]


@dataclass
class ResultadoPublicacao:
    id_externo: str
    link: str = ""


class Plataforma(ABC):
    nome: str = ""
    formatos: tuple[str, ...] = ()

    @abstractmethod
    def publicar(self, formato: str, midias: list[Path], legenda: str, titulo: str = "") -> ResultadoPublicacao: ...

    @staticmethod
    def url_publica(arquivo: Path) -> str:
        """As APIs da Meta baixam a mídia por URL: servimos data/midia pelo painel web."""
        rel = arquivo.resolve().relative_to(settings().dir_midia.resolve())
        return f"{settings().url_publica}/midia/{rel.as_posix()}"
