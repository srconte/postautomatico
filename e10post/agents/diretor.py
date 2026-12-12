"""Agente Diretor de Criação: transforma o SEU texto de especificações + logo
em toda a configuração do sistema (marca, cores, estilo das artes, fotos/vídeos,
tipos de conteúdo e agenda). Você só escreve como quer; ele monta o resto.
"""
from __future__ import annotations

import base64
import colorsys
import io
import json
import logging
from datetime import datetime
from pathlib import Path

from PIL import Image
from pydantic import BaseModel, Field

from .. import config
from ..config import DIR_CONFIG_USUARIO, agenda, caminho, marca, pilares, settings
from ..llm import gerar_estruturado, pesquisar_web
from .designer import ESTILOS

log = logging.getLogger(__name__)
ARQ_BRIEFING = DIR_CONFIG_USUARIO / "briefing.json"


# ----------------------------------------------------------------------
# Cores do logo (funciona sem IA)
# ----------------------------------------------------------------------
def _hex(c) -> str:
    return "#{:02X}{:02X}{:02X}".format(*c[:3])


def cores_do_logo(arquivo: Path) -> dict[str, str]:
    """Extrai a paleta do logo: principal (mais presente/escura), secundária e destaque (mais viva)."""
    im = Image.open(arquivo).convert("RGBA")
    im.thumbnail((200, 200))
    dados = im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()
    pixels = [p[:3] for p in dados if p[3] > 200]
    # ignora quase-branco e quase-preto (fundo/contorno)
    uteis = [p for p in pixels if 25 < sum(p) / 3 < 235 or max(p) - min(p) > 40]
    if len(uteis) < 20:
        return {}
    base = Image.new("RGB", (len(uteis), 1))
    base.putdata(uteis)
    pal = base.quantize(colors=8, method=Image.Quantize.MEDIANCUT)
    paleta = pal.getpalette()
    total = len(uteis)
    # ignora cores raras (misturas de borda/antisserrilhado)
    cores = [tuple(paleta[i * 3:i * 3 + 3]) for n, i in sorted(pal.getcolors(), reverse=True) if n / total >= 0.04]
    unicas: list = []
    for c in cores:  # junta tons quase iguais
        if all(sum((c[i] - u[i]) ** 2 for i in range(3)) > 45 ** 2 for u in unicas):
            unicas.append(c)
    cores = unicas
    if not cores:
        return {}

    def sat(c):
        return colorsys.rgb_to_hsv(*(x / 255 for x in c))[1]

    def lumin(c):  # luminância relativa (0 = preto, 1 = branco)
        r, g, b = (((x / 255) / 12.92) if x / 255 <= 0.04045 else (((x / 255) + 0.055) / 1.055) ** 2.4 for x in c)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    # principal (fundo das artes): de preferência a cor escura do logo (visual mais elegante e legível);
    # se não houver, a mais presente que aguenta texto branco por cima
    muito_escuras = [c for c in cores if lumin(c) < 0.12]
    escuras = [c for c in cores if lumin(c) < 0.4]
    principal = (muito_escuras or escuras or [min(cores, key=lumin)])[0]
    restantes = [c for c in cores if c != principal]
    destaque = max(restantes, key=sat) if restantes else (255, 193, 7)
    if sat(destaque) < 0.25:
        destaque = (255, 193, 7)
    outras = [c for c in restantes if c != destaque]
    # secundária: outra cor do logo, ou uma versão mais clara da principal
    secundaria = outras[0] if outras else tuple(min(255, int(x + (255 - x) * 0.35)) for x in principal)
    texto = (255, 255, 255) if lumin(principal) < 0.4 else (20, 24, 32)
    return {"cor_primaria": _hex(principal), "cor_secundaria": _hex(secundaria),
            "cor_destaque": _hex(destaque), "cor_texto": _hex(texto)}


# ----------------------------------------------------------------------
# Plano criativo (gerado pelo Claude)
# ----------------------------------------------------------------------
class Pilar(BaseModel):
    chave: str = Field(description="identificador curto, minúsculo, com _ (ex.: dica_vendas)")
    nome: str
    descricao: str = Field(description="instrução detalhada para o redator produzir esse tipo de post")
    carrossel: bool = False


class Horario(BaseModel):
    horario: str = Field(description="HH:MM")
    pilares: list[str] = Field(description="chaves dos tipos que se alternam neste horário")


class PlanoCriativo(BaseModel):
    resumo_para_o_dono: str = Field(description="Explique em português simples o que você configurou e por quê")
    # marca
    nome: str
    instagram: str
    site: str
    whatsapp: str
    descricao: str
    publico_alvo: list[str]
    servicos: list[str]
    vantagens: list[str]
    provas_sociais: list[str] = Field(description="só fatos reais encontrados; senão lista vazia")
    chamada_padrao: str
    tom_de_voz: str
    proibido: list[str]
    hashtags_base: list[str]
    # visual
    cor_primaria: str = Field(description="#RRGGBB, cor de fundo principal (precisa contrastar com cor_texto)")
    cor_secundaria: str = Field(description="#RRGGBB")
    cor_destaque: str = Field(description="#RRGGBB, detalhes e ênfases")
    cor_texto: str = Field(description="#RRGGBB, texto sobre a cor principal")
    estilos: list[str] = Field(description=f"1 a 4 estilos de arte, em ordem de preferência, entre: {list(ESTILOS)}")
    usar_fotos: bool = Field(description="usar fotos reais de banco de imagens nas artes")
    usar_videos: bool = Field(description="usar vídeos reais de banco de vídeos nos reels")
    direcao_de_imagem: str = Field(description="como devem ser as fotos/vídeos (pessoas, ambiente, clima, o que evitar)")
    buscas_padrao: list[str] = Field(description="5 a 10 buscas EM INGLÊS para banco de imagens, alinhadas à direção")
    # conteúdo e agenda
    pilares: list[Pilar]
    feed: list[Horario]
    reels: list[Horario]
    stories: list[Horario] = Field(description="cada story com UM pilar na lista")


def _imagem_bloco(arquivo: Path) -> dict:
    im = Image.open(arquivo).convert("RGBA")
    im.thumbnail((800, 800))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                        "data": base64.b64encode(buf.getvalue()).decode()}}


def briefing_salvo() -> dict:
    if ARQ_BRIEFING.exists():
        return json.loads(ARQ_BRIEFING.read_text(encoding="utf-8"))
    return {}


def configurar(texto: str) -> dict:
    """Lê o briefing (+ logo) e aplica toda a configuração. Devolve o registro salvo."""
    m = dict(marca())
    visual = dict(m.get("visual", {}))
    logo = caminho(visual.get("logo", "assets/logo.png"))
    tem_logo = logo.exists()
    cores_logo = cores_do_logo(logo) if tem_logo else {}
    registro = {"texto": texto, "data": datetime.now(settings().fuso).isoformat(), "cores_do_logo": cores_logo}

    if not settings().tem_claude:
        # Sem IA: aplica as cores do logo e guarda suas diretrizes para quando a IA for ligada
        visual.update(cores_logo)
        m["visual"] = visual
        m["diretrizes_do_dono"] = texto
        config.salvar_marca(m)
        registro["resumo"] = ("Cores aplicadas a partir do logo. Conecte o Claude em Configurações e clique em "
                              "'Configurar tudo' de novo para os agentes montarem o restante pelo seu texto.")
        _salvar_registro(registro)
        return registro

    # 1) Pesquisa a empresa na internet (para não depender de você preencher dados)
    pesquisa = ""
    try:
        pesquisa = pesquisar_web(
            "Você pesquisa empresas para uma agência de marketing. Relate só fatos encontrados, com as fontes.",
            f"Pesquise a empresa '{m.get('nome', '')}' (site: {m.get('site', '')}, Instagram: {m.get('instagram', '')}). "
            f"Diretrizes do dono para contexto:\n{texto}\n\n"
            "Quero: o que a empresa faz, serviços/cursos, público, diferenciais, números/provas reais, contatos.",
            max_buscas=6, tarefa="diretor")
    except Exception:
        log.exception("Pesquisa da empresa falhou; seguindo só com o texto do dono")

    # 2) Monta o plano criativo completo
    sistema = (
        "Você é o Diretor de Criação de uma agência que cuida do Instagram da empresa do cliente. "
        "O dono escreveu como quer o conteúdo (fotos, vídeos, estilo, assuntos). Sua função é transformar isso "
        "em uma configuração completa e coerente. Regras:\n"
        "- Siga as diretrizes do dono acima de tudo; complete o que ele não disse com boas práticas de Instagram.\n"
        "- Dados da empresa: use o que o dono disse e o que a pesquisa encontrou. NÃO invente números ou depoimentos.\n"
        "- Cores: baseie-se no logo (anexo) e na paleta extraída; garanta contraste para leitura.\n"
        f"- Estilos de arte disponíveis: {json.dumps(ESTILOS, ensure_ascii=False)}\n"
        "- Agenda: se o dono não disser quantidade, use 1 feed, 1 reel e 3 a 4 stories por dia em bons horários.\n"
        "- Cada chave de pilar usada na agenda precisa existir em 'pilares'. Pilares de carrossel só no feed.\n"
        "- Sempre inclua um pilar de tendência viral do nicho com a chave 'tendencia_telecom' se o nicho for telecom "
        "(o sistema já caça tendências para ele)."
    )
    conteudo: list = []
    if tem_logo:
        conteudo.append(_imagem_bloco(logo))
    conteudo.append({"type": "text", "text": (
        f"DIRETRIZES DO DONO (texto de especificações):\n{texto}\n\n"
        f"Paleta extraída do logo: {json.dumps(cores_logo)}\n\n"
        f"Configuração atual (para aproveitar o que fizer sentido):\n"
        f"{json.dumps({k: v for k, v in m.items() if k != 'visual'}, ensure_ascii=False)}\n"
        f"Pilares atuais: {json.dumps(pilares(), ensure_ascii=False)}\n\n"
        f"PESQUISA SOBRE A EMPRESA:\n{pesquisa or '(sem resultados)'}")})
    plano = gerar_estruturado(sistema, conteudo, PlanoCriativo, esforco="high", tarefa="diretor")
    aplicar(plano, texto)
    registro["resumo"] = plano.resumo_para_o_dono
    registro["plano"] = plano.model_dump()
    _salvar_registro(registro)
    return registro


def _salvar_registro(r: dict) -> None:
    DIR_CONFIG_USUARIO.mkdir(parents=True, exist_ok=True)
    ARQ_BRIEFING.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")


def aplicar(p: PlanoCriativo, texto: str) -> None:
    import re

    m = dict(marca())
    for campo in ("nome", "instagram", "site", "whatsapp", "descricao", "publico_alvo", "servicos", "vantagens",
                  "provas_sociais", "chamada_padrao", "tom_de_voz", "proibido"):
        valor = getattr(p, campo)
        if valor:
            m[campo] = valor
    m["hashtags_base"] = [h if h.startswith("#") else f"#{h}" for h in p.hashtags_base]
    m["diretrizes_do_dono"] = texto
    v = dict(m.get("visual", {}))
    for c in ("cor_primaria", "cor_secundaria", "cor_destaque", "cor_texto"):
        if re.fullmatch(r"#[0-9a-fA-F]{6}", getattr(p, c)):
            v[c] = getattr(p, c)
    v["estilos"] = [e for e in p.estilos if e in ESTILOS] or ["gradiente"]
    v["usar_fotos"], v["usar_videos"] = p.usar_fotos, p.usar_videos
    v["direcao_de_imagem"], v["buscas_padrao"] = p.direcao_de_imagem, p.buscas_padrao
    m["visual"] = v
    config.salvar_marca(m)

    ag = dict(agenda())
    novos = {re.sub(r"[^a-z0-9_]", "_", x.chave.lower()): {"nome": x.nome, "descricao": x.descricao,
                                                           "carrossel": x.carrossel} for x in p.pilares}
    ok = lambda h: bool(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", h))  # noqa: E731
    feed = [{"horario": h.horario, "pilares_rotativos": [k for k in h.pilares if k in novos]} for h in p.feed if ok(h.horario)]
    reels = [{"horario": h.horario, "pilares_rotativos": [k for k in h.pilares if k in novos]} for h in p.reels if ok(h.horario)]
    stories = [{"horario": h.horario, "pilar": h.pilares[0]} for h in p.stories if ok(h.horario) and h.pilares and h.pilares[0] in novos]
    if novos and (feed or reels or stories):
        ag["pilares"] = novos
        ag["instagram"] = {"feed": [f for f in feed if f["pilares_rotativos"]],
                           "reels": [r for r in reels if r["pilares_rotativos"]], "stories": stories}
        config.salvar_agenda(ag)
