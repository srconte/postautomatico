from __future__ import annotations

import yaml

from ..config import marca, pilares


def descricao_pilar(chave: str) -> str:
    p = pilares().get(chave, {})
    return f"{p.get('nome', chave)}: {p.get('descricao', '')}"


def contexto_marca() -> str:
    """Ficha da marca em texto, colocada no início do prompt de todos os agentes."""
    m = dict(marca())
    visual = m.pop("visual", {}) or {}
    if visual.get("direcao_de_imagem"):
        m["direcao_de_imagem"] = visual["direcao_de_imagem"]
    return "FICHA OFICIAL DA MARCA (fonte única de verdade sobre a empresa):\n" + yaml.safe_dump(
        m, allow_unicode=True, sort_keys=False
    )
