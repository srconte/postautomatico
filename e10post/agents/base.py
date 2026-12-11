from __future__ import annotations

import yaml

from ..config import marca, pilares


def descricao_pilar(chave: str) -> str:
    p = pilares().get(chave, {})
    return f"{p.get('nome', chave)}: {p.get('descricao', '')}"


def contexto_marca() -> str:
    """Ficha da marca em texto, colocada no início do prompt de todos os agentes."""
    m = dict(marca())
    m.pop("visual", None)
    return "FICHA OFICIAL DA MARCA (fonte única de verdade sobre a empresa):\n" + yaml.safe_dump(
        m, allow_unicode=True, sort_keys=False
    )
