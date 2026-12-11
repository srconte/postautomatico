"""Interface comum: cada rede social implementa `publicar`."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from ..config import settings


@dataclass
class ResultadoPublicacao:
    id_externo: str
    link: str = ""


class Plataforma(ABC):
    nome: str = ""
    formatos: tuple[str, ...] = ()

    @abstractmethod
    def publicar(self, formato: str, midias: list[Path], legenda: str) -> ResultadoPublicacao: ...

    @staticmethod
    def url_publica(arquivo: Path) -> str:
        """As APIs da Meta baixam a mídia por URL: servimos data/midia pelo painel web."""
        rel = arquivo.resolve().relative_to(settings().dir_midia.resolve())
        return f"{settings().url_publica}/midia/{rel.as_posix()}"
