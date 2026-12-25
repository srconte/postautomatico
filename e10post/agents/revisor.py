"""Agente Revisor: controle de qualidade antes de qualquer publicação."""
from __future__ import annotations

from pydantic import BaseModel, Field

from ..config import settings
from ..llm import gerar_estruturado
from .base import contexto_marca
from .redator import Conteudo


class Parecer(BaseModel):
    aprovado: bool
    problemas: list[str] = Field(description="Problemas encontrados; vazio se estiver tudo certo")
    conteudo_corrigido: Conteudo | None = Field(
        default=None, description="Versão corrigida, só quando houver problema que dá para corrigir")


def revisar(formato: str, c: Conteudo) -> tuple[Conteudo, Parecer]:
    if not settings().tem_ia:
        return c, Parecer(aprovado=True, problemas=["(modo demonstração: revisão automática desligada)"])
    sistema = (
        "Você é o Revisor de marca e qualidade da E10 Educacional. Seu trabalho é impedir que algo errado "
        "seja publicado. Verifique:\n"
        "1. Afirmações sobre a E10 que NÃO estão na ficha (números, clientes, promessas) -> problema grave.\n"
        "2. Itens da lista 'proibido'.\n"
        "3. Português (ortografia, concordância), clareza e tom de voz.\n"
        "4. Tamanho dos textos das artes (precisam caber na imagem: títulos curtos).\n"
        "5. Frases de terceiros sem crédito, ou conteúdo que pareça copiado.\n"
        "Se houver problema corrigível, devolva conteudo_corrigido já ajustado e aprovado=true. "
        "Use aprovado=false só quando o post não deve ir ao ar.\n\n" + contexto_marca()
    )
    pedido = f"Formato: {formato}\nConteúdo para revisar (JSON):\n{c.model_dump_json(indent=2)}"
    parecer = gerar_estruturado(sistema, pedido, Parecer, esforco="medium")
    novo = parecer.conteudo_corrigido
    if not novo:
        return c, parecer
    for campo in ("estilo_visual", "estrategia", "clima_musica", "ganchos"):  # o Revisor às vezes esquece de repetir
        if not getattr(novo, campo):
            setattr(novo, campo, getattr(c, campo))
    return novo, parecer
