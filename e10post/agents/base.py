from __future__ import annotations

import yaml

from ..config import marca

PILARES = {
    "vantagens_e10": "Post institucional mostrando UMA vantagem/diferencial da E10 (use só o que está na ficha da marca).",
    "vantagens_e10_video": "Vídeo curto apresentando 3 vantagens da E10 de forma dinâmica.",
    "o_que_a_e10_faz": "Explica um serviço da E10 e para quem ele é (use só o que está na ficha).",
    "dica_vendas_carrossel": "Carrossel educativo com uma técnica de vendas para telecom/provedores, passo a passo.",
    "dica_vendas_video": "Vídeo curto com uma dica prática de vendas para vendedores de internet/telecom.",
    "dica_rapida": "Uma dica rápida e prática (vendas, atendimento ou retenção) que cabe em um story.",
    "frase_vendas": "Frase motivacional/de impacto sobre vendas, curta e marcante, autoral.",
    "telecom_curiosidade": "Curiosidade ou novidade do mundo telecom (fibra, 5G, Wi-Fi, mercado ISP) ligada a vendas.",
    "tendencia_telecom": "Conteúdo inspirado num assunto/vídeo viral de telecom, recriado com o olhar da E10 (nunca copiar).",
    "chamada_acao": "Story de chamada para ação: conversar com a E10 / conhecer os treinamentos.",
}


def contexto_marca() -> str:
    """Ficha da marca em texto, colocada no início do prompt de todos os agentes."""
    m = dict(marca())
    m.pop("visual", None)
    return "FICHA OFICIAL DA MARCA (fonte única de verdade sobre a empresa):\n" + yaml.safe_dump(
        m, allow_unicode=True, sort_keys=False
    )
