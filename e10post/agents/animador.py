"""Agente Animador: vídeos em MOTION GRAPHICS (tudo animado, quadro a quadro), nas cores e no logo da marca.

Cada cena do roteiro tem um "tipo" e vira uma animação própria:
  gancho     -> palavras entram uma a uma, com pulo (kinetic typography)
  numero     -> contador que sobe até a estatística + barra/anel enchendo
  lista      -> itens entrando com ✓ um de cada vez (dicas, passos)
  etapas     -> cartões em sequência que acendem (ex.: S-P-I-N, funil, método)
  objecao    -> conversa: balão do cliente com a objeção, resposta do vendedor sendo digitada
  comparacao -> tela dividida "Errado x Certo" / "Antes x Depois"
  historia   -> foto de fundo com zoom + legenda aparecendo (storytelling)
  frase      -> frase de impacto com destaque animado
  cta        -> logo + chamada para ação pulsando
  chat       -> conversa de WhatsApp entre cliente e vendedor, mensagem a mensagem
  ligacao    -> tela de ligação (cliente ligando) com onda de voz e cronômetro
  quiz       -> pergunta com alternativas, contagem 3-2-1 e revelação da certa (gera comentários)
  grafico    -> barras crescendo com os números (antes x depois, comparativos)
  personagens-> animação 2D: cliente e vendedor desenhados, com emoção (bravo, neutro, feliz...), boca mexendo
                quando falam e balões de fala (objeções, cliente bravo, retenção)
  casa       -> CARTOON da casa em corte: poste, fibra com a luz correndo, ONU, roteador soltando Wi-Fi e os
                aparelhos conectando. Variações (rotulo): caminho | ruim (roteador escondido) | bom | frequencias
  fluxo      -> caminho animado (ex.: Provedor -> Fibra -> ONU -> Roteador -> Celular) com o "sinal" correndo

Legenda dinâmica: a fala do locutor aparece palavra por palavra (a palavra dita acende), como nos vídeos que viralizam.
Cada cena entra com um "punch" (zoom rápido) para dar ritmo.

Fundo vivo: manchas de cor da marca flutuando, partículas e barra de progresso do vídeo.
Os quadros são desenhados com Pillow e enviados direto ao ffmpeg (sem arquivos temporários).
"""
from __future__ import annotations

import math
import random
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from ..config import caminho, marca
from . import designer
from .designer import _cor, _fonte, _visual, limpar

W, H = 1080, 1920
FPS = 30
MARGEM = 90
TIPOS = ("gancho", "numero", "lista", "etapas", "objecao", "comparacao", "historia", "frase", "cta",
         "chat", "ligacao", "quiz", "grafico", "fluxo", "personagens", "casa")
Y_LEGENDA = H - 330  # faixa da legenda dinâmica (as cenas evitam desenhar aqui)


# ----------------------------------------------------------------------
# curvas de animação (0..1 -> 0..1)
# ----------------------------------------------------------------------
def _lim(x: float) -> float:
    return max(0.0, min(1.0, x))


def sai(x: float) -> float:          # desacelera no fim
    x = _lim(x)
    return 1 - (1 - x) ** 3


def mola(x: float) -> float:         # passa do ponto e volta (pulo)
    x = _lim(x)
    c = 1.70158 * 1.4
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


def _prog(t: float, inicio: float, dur: float = 0.45) -> float:
    return _lim((t - inicio) / dur)


def _mistura(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# ----------------------------------------------------------------------
# paleta e peças fixas
# ----------------------------------------------------------------------
class Estilo:
    def __init__(self) -> None:
        v = _visual()
        self.pri = _cor(v.get("cor_primaria", "#0B2D5B"))
        self.sec = _cor(v.get("cor_secundaria", "#13A8E0"))
        self.dest = _cor(v.get("cor_destaque", "#FFC107"))
        self.txt = _cor(v.get("cor_texto", "#FFFFFF"))
        self.escuro = _mistura(self.pri, (0, 0, 0), 0.45)
        logo = caminho(v.get("logo", "assets/logo.png"))
        self.logo = None
        if logo.exists():
            self.logo = Image.open(logo).convert("RGBA")
        self.nome = marca().get("nome", "E10")


def _fundo_vivo(e: Estilo, semente: int, ilustracao: Image.Image | None = None) -> Image.Image:
    """Imagem maior que a tela com manchas de cor desfocadas: recortada com deslocamento, dá a sensação de movimento.

    Com 'ilustracao' (a última desenhada pelo GPT), ela vira o fundo, desfocada e escurecida: o vídeo todo parece
    acontecer no mesmo lugar e o texto continua legível.
    """
    if ilustracao is not None:
        pequena = designer_cobrir(ilustracao, (W + 400) // 4, (H + 400) // 4).filter(ImageFilter.GaussianBlur(7))
        grande = pequena.resize((W + 400, H + 400), Image.BICUBIC)
        return Image.blend(grande, Image.new("RGB", grande.size, _mistura(e.escuro, e.pri, 0.6)), 0.70)
    rnd = random.Random(semente)
    big = Image.new("RGB", (W + 400, H + 400), e.escuro)
    d = ImageDraw.Draw(big)
    # a cor de baixo muda de cena para cena (senão o vídeo fica todo igual)
    baixo = (e.pri, _mistura(e.pri, e.sec, 0.45), _mistura(e.escuro, e.dest, 0.28))[semente % 3]
    for y in range(0, H + 400, 8):  # degradê vertical
        d.rectangle((0, y, W + 400, y + 8), fill=_mistura(e.escuro, baixo, y / (H + 400)))
    camada = Image.new("RGBA", big.size, (0, 0, 0, 0))
    dc = ImageDraw.Draw(camada)
    for cor in (e.sec, e.dest, e.sec, e.pri):
        r = rnd.randint(260, 520)
        x, y = rnd.randint(0, W + 400), rnd.randint(0, H + 400)
        dc.ellipse((x - r, y - r, x + r, y + r), fill=(*cor, rnd.randint(60, 110)))
    camada = camada.filter(ImageFilter.GaussianBlur(140))
    big.paste(camada, (0, 0), camada)
    return big


def designer_cobrir(img: Image.Image, largura: int, altura: int) -> Image.Image:
    """Corta e redimensiona para preencher (como 'cover' no CSS)."""
    return ImageOps.fit(img.convert("RGB"), (largura, altura), Image.LANCZOS)


def _camera(foto: Image.Image, z: float, x: float, y: float) -> Image.Image:
    """Enquadra a imagem com zoom z e centro (x, y) em 0..1. Posição fracionada: o movimento não treme."""
    lw, lh = W / z, H / z
    x0 = _lim(x) * (W - lw)
    y0 = _lim(y) * (H - lh)
    return foto.transform((W, H), Image.AFFINE, (1 / z, 0, x0, 0, 1 / z, y0), Image.BILINEAR)


# (zoom inicial, final, x inicial, final, y inicial, final) do 1º plano; o 2º plano corta para mais perto
MOVIMENTOS = ((1.04, 1.16, .5, .5, .5, .5), (1.16, 1.16, .1, .9, .5, .5), (1.18, 1.05, .5, .5, .4, .5),
              (1.16, 1.16, .5, .5, .95, .2), (1.16, 1.16, .9, .1, .5, .5))


def _plano(foto: Image.Image, t: float, dur: float, semente: int, tipo: str = "") -> Image.Image:
    """Câmera em movimento; em cena mais longa, corta para um plano mais fechado no meio (ritmo de edição)."""
    corte = dur * 0.52 if dur >= 3.4 else dur + 1
    if t < corte:
        z0, z1, x0, x1, y0, y1 = MOVIMENTOS[semente % len(MOVIMENTOS)]
        p = _lim(t / min(corte, dur))
    else:
        alvo = 0.12 if tipo == "gancho" else 0.62  # longe do texto: em cima no gancho, embaixo nas outras
        z0, z1, x0, x1, y0, y1 = 1.24, 1.36, .5, .5, alvo, alvo
        p = _lim((t - corte) / (dur - corte))
    p = p * p * (3 - 2 * p) * 0.5 + p * 0.5
    return _camera(foto, z0 + (z1 - z0) * p, x0 + (x1 - x0) * p, y0 + (y1 - y0) * p)


def _veu(e: Estilo, tipo: str) -> Image.Image:
    """Escurece onde vai o texto. Uma coluna esticada: rápido de criar e sem degraus."""
    col = Image.new("L", (1, H))
    for y in range(H):
        f = y / H
        topo, baixo = _lim((0.42 - f) / 0.30), _lim((f - 0.50) / 0.28)
        a = {"gancho": max(0.86 * topo, 0.55 * baixo), "cta": 0.74}.get(tipo, max(0.45 * _lim((0.16 - f) / 0.16), 0.90 * baixo))
        col.putpixel((0, y), int(255 * a))
    return col.resize((W, H))


def _figurinha(img: Image.Image, largura: int, altura: int) -> Image.Image | None:
    """Recorte com contorno branco e sombra (cara de adesivo). None se a imagem não veio com fundo transparente."""
    alfa = img.getchannel("A").point(lambda v: 255 if v > 40 else 0)
    caixa = alfa.getbbox()
    cantos = [alfa.getpixel(p) for p in ((2, 2), (img.width - 3, 2), (2, img.height // 2), (img.width - 3, img.height // 2))]
    if not caixa or sum(1 for c in cantos if c) >= 3:
        return None
    img = img.crop(caixa)
    borda = 46
    img.thumbnail((largura - 2 * borda, altura - 2 * borda), Image.LANCZOS)
    tela = Image.new("RGBA", (img.width + 2 * borda, img.height + 2 * borda), (0, 0, 0, 0))
    forma = Image.new("L", tela.size, 0)
    forma.paste(img.getchannel("A"), (borda, borda))
    contorno = forma.filter(ImageFilter.GaussianBlur(7)).point(lambda v: min(255, max(0, (v - 14) * 14)))
    sombra = contorno.filter(ImageFilter.GaussianBlur(14)).point(lambda v: int(v * 0.5))
    tela.paste((0, 0, 0, 255), (0, 14), sombra.crop((0, 0, tela.width, tela.height - 14)))
    tela.paste((255, 255, 255, 255), (0, 0), contorno)
    tela.alpha_composite(Image.composite(img, Image.new("RGBA", img.size, (0, 0, 0, 0)), img.getchannel("A")), (borda, borda))
    return tela


class Quadro:
    """Desenha um quadro da cena: fundo em movimento + elementos + logo + barra de progresso."""

    def __init__(self, e: Estilo, fundo: Image.Image, foto: Image.Image | None = None, tipo: str = "historia",
                 figurinha: Image.Image | None = None, semente: int = 0):
        self.e, self.fundo, self.foto, self.figurinha, self.semente = e, fundo, foto, figurinha, semente
        self.tipo = tipo
        self.veu = _veu(e, tipo) if foto is not None else None
        rnd = random.Random(7)
        self.particulas = [(rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(3, 9), rnd.uniform(20, 60))
                           for _ in range(26)]

    def base(self, t: float, t_global: float, dur: float) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        if self.foto is not None:
            img = _plano(self.foto, t, dur, self.semente, self.tipo)
            img.paste(self.e.escuro, (0, 0, W, H), self.veu)
        else:
            ox = int(200 + 160 * math.sin(t_global * 0.35))
            oy = int(200 + 160 * math.cos(t_global * 0.27))
            img = self.fundo.crop((ox, oy, ox + W, oy + H))
        d = ImageDraw.Draw(img, "RGBA")
        for x, y, r, vel in self.particulas:
            yy = (y - t_global * vel) % H
            d.ellipse((x - r, yy - r, x + r, yy + r), fill=(*self.e.txt, 38))
        if self.figurinha is not None:
            self._figura(img, d, t)
        return img, d

    def _figura(self, img: Image.Image, d: ImageDraw.ImageDraw, t: float) -> None:
        """Personagem/objeto recortado: raios girando atrás, entra com pulo e fica balançando."""
        cx, base = W / 2, Y_LEGENDA - 50
        cy = base - self.figurinha.height / 2
        p = _prog(t, 0.12, 0.5)
        if p <= 0:
            return
        for k in range(9):
            ang = t * 0.35 + k * math.tau / 9
            r = 1500 * sai(p)
            d.polygon([(cx, cy), (cx + r * math.cos(ang), cy + r * math.sin(ang)),
                       (cx + r * math.cos(ang + 0.34), cy + r * math.sin(ang + 0.34))], fill=(*self.e.sec, 34))
        s = max(0.05, mola(p))
        fig = self.figurinha
        if abs(s - 1) > 0.004:
            fig = fig.resize((max(2, int(fig.width * s)), max(2, int(fig.height * s))), Image.BILINEAR)
        fig = fig.rotate(2.6 * math.sin(t * 2.0) + 9 * (1 - _lim(p)), Image.BILINEAR)
        dy = 12 * math.sin(t * 2.7)
        img.paste(fig, (int(cx - fig.width / 2), int(base - self.figurinha.height / 2 - fig.height / 2 + dy)), fig)

    def acabamento(self, img: Image.Image, d: ImageDraw.ImageDraw, t_global: float, total: float) -> Image.Image:
        if self.e.logo is not None:
            logo = self.e.logo.copy()
            logo.thumbnail((260, 110))
            pad = 16
            d.rounded_rectangle((MARGEM - pad, 80 - pad, MARGEM + logo.width + pad, 80 + logo.height + pad),
                                radius=20, fill=(255, 255, 255, 230))
            img.paste(logo, (MARGEM, 80), logo)
        else:
            d.text((MARGEM, 90), self.e.nome.upper(), font=_fonte(44, "ExtraBold"), fill=self.e.txt)
        # barra de progresso do vídeo (prende a atenção até o fim)
        d.rectangle((0, H - 14, W, H), fill=(*self.e.txt, 40))
        d.rectangle((0, H - 14, int(W * _lim(t_global / max(total, 0.1))), H), fill=self.e.dest)
        return img


# ----------------------------------------------------------------------
# utilidades de texto
# ----------------------------------------------------------------------
def _linhas(d: ImageDraw.ImageDraw, texto: str, fonte, largura: int) -> list[str]:
    return designer._quebrar(d, limpar(texto), fonte, largura)


def _texto_centro(d, texto, fonte, y, cor, largura=W - 2 * MARGEM, alfa=255, entrelinha=1.15) -> int:
    for linha in _linhas(d, texto, fonte, largura):
        lw = d.textlength(linha, font=fonte)
        d.text(((W - lw) / 2, y), linha, font=fonte, fill=(*cor[:3], int(alfa)))
        y += int(fonte.size * entrelinha)
    return y


def _caixa_texto(d, texto, fonte, largura) -> int:
    return len(_linhas(d, texto, fonte, largura)) * int(fonte.size * 1.15)


def _legenda(d, e: Estilo, texto: str, t: float, inicio: float = 0.6, y: int = 1460):
    """Texto de apoio no rodapé, entrando de baixo."""
    if not texto:
        return
    p = sai(_prog(t, inicio, 0.5))
    if p <= 0:
        return
    _texto_centro(d, texto, _fonte(46, "Medium"), y + int(40 * (1 - p)), e.txt, alfa=230 * p)


# ----------------------------------------------------------------------
# cenas
# ----------------------------------------------------------------------
def _contorno(e: Estilo, c: dict) -> dict:
    """Texto sobre ilustração leva contorno escuro para ler bem em qualquer fundo."""
    return {"stroke_width": 7, "stroke_fill": e.escuro} if c.get("_img") else {}


def cena_gancho(img, d, e, c, t):
    palavras = limpar(c.get("titulo", "")).split()
    com_img = bool(c.get("_img"))
    tamanho = 124 if len(palavras) <= 5 else 104
    while True:  # diminui até caber (com ilustração, o texto fica só na parte de cima)
        fonte = _fonte(tamanho, "Black")
        linhas, atual = [], []
        for p in palavras:
            if atual and d.textlength(" ".join(atual + [p]), font=fonte) > W - 2 * MARGEM:
                linhas.append(atual)
                atual = [p]
            else:
                atual.append(p)
        if atual:
            linhas.append(atual)
        altura = len(linhas) * int(fonte.size * 1.18)
        larga = max((d.textlength(p, font=fonte) for p in palavras), default=0)
        if tamanho <= 60 or (altura <= (470 if com_img else 900) and larga <= W - 2 * MARGEM):
            break
        tamanho -= 6
    y = 250 if com_img else (H - altura) // 2 - 120
    borda = _contorno(e, c)
    k = 0
    destaque = max(range(len(palavras)), key=lambda i: len(palavras[i])) if palavras else -1
    for ln in linhas:
        largura = d.textlength(" ".join(ln), font=fonte)
        x = (W - largura) / 2
        for p in ln:
            prog = _prog(t, 0.10 * k, 0.32)
            if prog > 0:
                s = mola(prog)
                dy = int(70 * (1 - s))
                alfa = int(255 * _lim(prog * 2))
                if k == destaque:  # a palavra-chave ganha uma tarja que abre
                    lw = d.textlength(p, font=fonte)
                    meio, meia = x + lw / 2, (lw / 2 + 20) * max(0.05, s)
                    d.rounded_rectangle((meio - meia, y + dy + 4, meio + meia, y + dy + fonte.size * 1.17), radius=20,
                                        fill=(*e.dest, alfa))
                    d.text((x, y + dy), p, font=fonte, fill=(*e.escuro, alfa))
                else:
                    d.text((x, y + dy), p, font=fonte, fill=(*e.txt, alfa), **borda)
            x += d.textlength(p + " ", font=fonte)
            k += 1
        y += int(fonte.size * 1.18)
    if com_img:
        if c.get("texto") and y < 700:
            p = sai(_prog(t, 0.10 * k + 0.2, 0.4))
            for ln in _linhas(d, c["texto"], _fonte(48, "Bold"), W - 2 * MARGEM)[:2]:
                f = _fonte(48, "Bold")
                d.text(((W - d.textlength(ln, font=f)) / 2, y + 22), ln, font=f, fill=(*e.txt, int(255 * p)),
                       stroke_width=5, stroke_fill=(*e.escuro, int(255 * p)))
                y += 58
        return
    # sublinhado que cresce
    p = sai(_prog(t, 0.10 * k + 0.1, 0.5))
    d.rounded_rectangle((W / 2 - 220 * p, y + 24, W / 2 + 220 * p, y + 38), radius=7, fill=e.dest)
    _legenda(d, e, c.get("texto", ""), t, 0.10 * k + 0.3, y + 90)


def _valor_numero(n: str) -> tuple[str, float, str, int]:
    """'73%' -> ('', 73, '%', 0); 'R$ 1.250' -> ('R$ ', 1250, '', 0); '2,5x' -> ('', 2.5, 'x', 1)."""
    import re
    m = re.search(r"(\d[\d.,]*)", n or "")
    if not m:
        return n or "", 0.0, "", 0
    bruto = m.group(1)
    dec = 0
    if "," in bruto:
        inteiro, frac = bruto.rsplit(",", 1)
        dec = len(frac)
        valor = float(inteiro.replace(".", "") + "." + frac)
    else:
        valor = float(bruto.replace(".", ""))
    return n[:m.start()], valor, n[m.end():], dec


def _fmt(v: float, dec: int) -> str:
    s = f"{v:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s


def cena_numero(img, d, e, c, t):
    pre, valor, suf, dec = _valor_numero(c.get("numero", ""))
    p = sai(_prog(t, 0.2, 1.4))
    cx, cy, r = W // 2, 760, 300
    # anel que enche junto com o número
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(*e.txt, 45), width=34)
    frac = (valor / 100 if suf.strip() == "%" and valor <= 100 else 1.0) * p
    if frac > 0:
        d.arc((cx - r, cy - r, cx + r, cy + r), -90, -90 + 360 * frac, fill=e.dest, width=34)
    texto = f"{pre}{_fmt(valor * p, dec)}{suf}" if valor else c.get("numero", "")
    fonte = _fonte(170 if len(texto) <= 5 else 120, "Black")
    s = mola(_prog(t, 0.0, 0.5))
    tw = d.textlength(texto, font=fonte)
    d.text(((W - tw) / 2, cy - fonte.size * 0.62 + 30 * (1 - s)), texto, font=fonte, fill=(*e.txt, int(255 * _lim(s))))
    y = cy + r + 80
    pt = sai(_prog(t, 0.6, 0.5))
    y = _texto_centro(d, c.get("titulo", ""), _fonte(64, "ExtraBold"), y + int(30 * (1 - pt)), e.txt, alfa=255 * pt)
    _legenda(d, e, c.get("texto", ""), t, 1.0, y + 30)
    if c.get("fonte_dado"):
        _texto_centro(d, "Fonte: " + c["fonte_dado"], _fonte(30, "Medium"), H - 150, e.txt, alfa=170 * pt)


def _titulo_topo(d, e, c, t, y=430) -> int:
    p = sai(_prog(t, 0.0, 0.5))
    return _texto_centro(d, c.get("titulo", ""), _fonte(78, "Black"), y + int(40 * (1 - p)), e.txt, alfa=255 * p)


def cena_lista(img, d, e, c, t):
    y = _titulo_topo(d, e, c, t) + 60
    itens = [i for i in (c.get("itens") or []) if i][:5]
    fonte = _fonte(54, "Bold")
    for k, item in enumerate(itens):
        p = sai(_prog(t, 0.5 + 0.45 * k, 0.45))
        if p <= 0:
            continue
        x0 = MARGEM + int(120 * (1 - p))
        altura = max(150, _caixa_texto(d, item, fonte, W - 2 * MARGEM - 170) + 60)
        d.rounded_rectangle((x0, y, W - MARGEM, y + altura), radius=34, fill=(*e.txt, int(30 * p)),
                            outline=(*e.txt, int(70 * p)), width=2)
        cx, cy = x0 + 62, y + altura // 2
        s = mola(_prog(t, 0.7 + 0.45 * k, 0.35))
        d.ellipse((cx - 36 * s, cy - 36 * s, cx + 36 * s, cy + 36 * s), fill=e.dest)
        if s > 0.6:
            d.line([(cx - 16, cy), (cx - 4, cy + 13), (cx + 18, cy - 13)], fill=e.escuro, width=9)
        ty = y + (altura - _caixa_texto(d, item, fonte, W - 2 * MARGEM - 170)) // 2
        for ln in _linhas(d, item, fonte, W - 2 * MARGEM - 170):
            d.text((x0 + 125, ty), ln, font=fonte, fill=(*e.txt, int(255 * p)))
            ty += int(fonte.size * 1.15)
        y += altura + 28


def cena_etapas(img, d, e, c, t):
    y = _titulo_topo(d, e, c, t, 380) + 60
    itens = [i for i in (c.get("itens") or []) if i][:5]
    n = max(1, len(itens))
    dur_cada = max(0.7, (c.get("_dur", 6) - 1.2) / n)
    ativo = int(_lim((t - 0.6) / (dur_cada * n)) * n) if t > 0.6 else -1
    for k, item in enumerate(itens):
        partes = item.split(":", 1)
        letra = partes[0].strip()[:14] if len(partes) == 2 else str(k + 1)
        desc = partes[1].strip() if len(partes) == 2 else item
        p = sai(_prog(t, 0.3 + 0.15 * k, 0.4))
        if p <= 0:
            continue
        aceso = k <= ativo
        altura = 215
        x0 = MARGEM + int(80 * (1 - p))
        fundo = (*e.dest, 255) if k == ativo else ((*e.txt, 45) if aceso else (*e.txt, 18))
        d.rounded_rectangle((x0, y, W - MARGEM, y + altura), radius=36, fill=fundo)
        fl = _fonte(80 if len(letra) <= 2 else 46, "Black")
        cor_l = e.escuro if k == ativo else e.dest
        lw = d.textlength(letra, font=fl)
        d.text((x0 + 95 - lw / 2, y + (altura - fl.size) / 2 - 8), letra, font=fl, fill=cor_l)
        fd = _fonte(48, "Bold")
        linhas = _linhas(d, desc, fd, W - MARGEM - x0 - 230)[:3]
        ty = y + (altura - len(linhas) * int(fd.size * 1.15)) / 2
        for ln in linhas:
            d.text((x0 + 200, ty), ln, font=fd, fill=(*(e.escuro if k == ativo else e.txt), int(255 * p)))
            ty += int(fd.size * 1.15)
        y += altura + 26


def _balao(d, x0, y, largura, texto, fonte, cor_fundo, cor_txt, direita: bool, p: float):
    linhas = _linhas(d, texto, fonte, largura - 80)
    altura = len(linhas) * int(fonte.size * 1.2) + 70
    if direita:
        x0 = W - MARGEM - largura
    s = mola(p)
    cx = x0 + (largura if direita else 0)
    caixa = (cx + (x0 - cx) * s, y + altura * (1 - s) / 2, cx + (x0 + largura - cx) * s, y + altura * (1 + s) / 2)
    if caixa[2] - caixa[0] < 20:
        return altura
    d.rounded_rectangle(caixa, radius=44, fill=cor_fundo)
    if p > 0.5:
        ty = y + 35
        for ln in linhas:
            d.text((x0 + 40, ty), ln, font=fonte, fill=cor_txt)
            ty += int(fonte.size * 1.2)
    return altura


def cena_objecao(img, d, e, c, t):
    y = _titulo_topo(d, e, c, t, 430) + 110
    fonte = _fonte(54, "Bold")
    objecao = c.get("objecao") or c.get("titulo", "")
    resposta = c.get("resposta") or c.get("texto", "")
    p1 = _prog(t, 0.4, 0.45)
    if p1 > 0:
        d.text((MARGEM + 10, y - 56), "CLIENTE", font=_fonte(30, "ExtraBold"), fill=(*e.txt, 190))
        y += _balao(d, MARGEM, y, 760, f"“{objecao}”", fonte, (*e.txt, 235), e.escuro, False, p1) + 110
    # resposta sendo "digitada"
    inicio = 1.3
    if t > inicio:
        vel = min(len(resposta) / 28, max(0.8, c.get("_dur", 6) - inicio - 1.0))  # termina antes da cena acabar
        n = int(len(resposta) * _lim((t - inicio) / max(0.5, vel)))
        parcial = resposta[:n]
        if n < len(resposta) and int(t * 3) % 2 == 0:
            parcial += "|"
        tw = d.textlength("VENDEDOR", font=_fonte(30, "ExtraBold"))
        d.text((W - MARGEM - tw - 10, y - 56), "VENDEDOR", font=_fonte(30, "ExtraBold"), fill=(*e.dest, 230))
        _balao(d, MARGEM, y, 820, parcial or " ", fonte, (*e.dest, 245), e.escuro, True, _prog(t, inicio, 0.4))
    elif t > 0.9:  # "digitando..."
        x = W - MARGEM - 200
        d.rounded_rectangle((x, y, W - MARGEM, y + 100), radius=40, fill=(*e.dest, 230))
        for k in range(3):
            a = 0.5 + 0.5 * math.sin(t * 9 - k)
            d.ellipse((x + 50 + k * 40, y + 40, x + 70 + k * 40, y + 60), fill=(*e.escuro, int(120 + 135 * a)))


def cena_comparacao(img, d, e, c, t):
    y = _titulo_topo(d, e, c, t, 400) + 70
    itens = c.get("itens") or []
    ruim = itens[0] if itens else "Errado"
    bom = itens[1] if len(itens) > 1 else c.get("texto", "Certo")
    rot = (c.get("rotulos") or ["ERRADO", "CERTO"])
    fonte = _fonte(54, "Bold")
    for k, (txt, cor, sinal) in enumerate(((ruim, (220, 60, 70), "✕"), (bom, (40, 190, 110), "✓"))):
        p = sai(_prog(t, 0.4 + 0.9 * k, 0.5))
        if p <= 0:
            continue
        altura = max(300, _caixa_texto(d, txt, fonte, W - 2 * MARGEM - 80) + 150)
        x0 = MARGEM + int((-1 if k == 0 else 1) * 160 * (1 - p))
        d.rounded_rectangle((x0, y, x0 + W - 2 * MARGEM, y + altura), radius=40, fill=(*cor, int(225 * p)))
        r = rot[k] if k < len(rot) else ""
        d.text((x0 + 40, y + 30), f"{r}".upper(), font=_fonte(36, "Black"), fill=(255, 255, 255))
        ty = y + 95
        for ln in _linhas(d, txt, fonte, W - 2 * MARGEM - 80):
            d.text((x0 + 40, ty), ln, font=fonte, fill=(255, 255, 255))
            ty += int(fonte.size * 1.15)
        y += altura + 40


def cena_historia(img, d, e, c, t):
    # ilustração/foto de fundo com câmera (no Quadro); aqui só o texto, encostado acima da legenda falada
    fonte, fonte2 = _fonte(76, "Black"), _fonte(46, "Bold")
    titulo = _linhas(d, c.get("titulo", ""), fonte, W - 2 * MARGEM)[:3]
    apoio = _linhas(d, c.get("texto", ""), fonte2, W - 2 * MARGEM)[:3] if c.get("texto") else []
    altura = len(titulo) * int(fonte.size * 1.12) + (len(apoio) * int(fonte2.size * 1.2) + 20 if apoio else 0)
    p = sai(_prog(t, 0.15, 0.5))
    y = Y_LEGENDA - 70 - altura + int(60 * (1 - p))
    borda = _contorno(e, c)
    if c.get("rotulo"):
        f = _fonte(36, "Black")
        s = mola(_prog(t, 0.05, 0.4))
        tw = d.textlength(c["rotulo"].upper(), font=f)
        d.rounded_rectangle((MARGEM, y - 84, MARGEM + (tw + 50) * s, y - 22), radius=26, fill=(*e.dest, int(255 * p)))
        if s > 0.8:
            d.text((MARGEM + 25, y - 76), c["rotulo"].upper(), font=f, fill=e.escuro)
    for ln in titulo:
        d.text((MARGEM, y), ln, font=fonte, fill=(*e.txt, int(255 * p)), **borda)
        y += int(fonte.size * 1.12)
    pt = sai(_prog(t, 0.7, 0.5))
    if pt > 0:
        for ln in apoio:
            d.text((MARGEM, y + 20), ln, font=fonte2, fill=(*e.txt, int(240 * pt)))
            y += int(fonte2.size * 1.2)


def cena_frase(img, d, e, c, t):
    if c.get("_img") == "fundo":
        return cena_historia(img, d, e, c, t)
    if c.get("_img") == "recorte":
        return cena_gancho(img, d, e, c, t)
    p = sai(_prog(t, 0.1, 0.6))
    fq = _fonte(300, "Black")
    d.text((MARGEM - 10, 430 - 40 * (1 - p)), "“", font=fq, fill=(*e.dest, int(200 * p)))
    fonte = _fonte(84, "Black")
    linhas = _linhas(d, c.get("titulo", ""), fonte, W - 2 * MARGEM)
    y = 720
    for k, ln in enumerate(linhas):
        pk = sai(_prog(t, 0.3 + 0.18 * k, 0.5))
        d.text((MARGEM + int(60 * (1 - pk)), y), ln, font=fonte, fill=(*e.txt, int(255 * pk)))
        y += int(fonte.size * 1.15)
    pm = sai(_prog(t, 0.4 + 0.18 * len(linhas), 0.6))
    d.rounded_rectangle((MARGEM, y + 30, MARGEM + 360 * pm, y + 44), radius=7, fill=e.dest)
    _legenda(d, e, c.get("texto", ""), t, 0.8 + 0.18 * len(linhas), y + 100)


def cena_cta(img, d, e, c, t):
    s = mola(_prog(t, 0.0, 0.6))
    if e.logo is not None:
        logo = e.logo.copy()
        lado = int(520 * max(0.05, s))
        logo.thumbnail((lado, lado))
        cx, cy = W // 2, 640
        r = max(logo.width, logo.height) // 2 + 60
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 255, 255, 235))
        img.paste(logo, (cx - logo.width // 2, cy - logo.height // 2), logo)
    y = 1020
    p = sai(_prog(t, 0.4, 0.5))
    y = _texto_centro(d, c.get("titulo", ""), _fonte(76, "Black"), y + int(30 * (1 - p)), e.txt, alfa=255 * p)
    botao = limpar(c.get("texto", "") or marca().get("chamada_padrao", "Fale com a gente"))
    pb = _prog(t, 0.9, 0.4)
    if pb > 0:
        pulso = 1 + 0.04 * math.sin(t * 6)
        fb = _fonte(44, "ExtraBold")
        linhas = _linhas(d, botao, fb, 760)[:2]
        bw = min(W - 2 * MARGEM, max(d.textlength(ln, font=fb) for ln in linhas) + 120) * pulso * mola(pb)
        bh = (len(linhas) * int(fb.size * 1.2) + 60) * pulso
        d.rounded_rectangle((W / 2 - bw / 2, y + 60, W / 2 + bw / 2, y + 60 + bh), radius=int(bh / 2), fill=e.dest)
        if pb > 0.6:
            ty = y + 60 + (bh - len(linhas) * int(fb.size * 1.2)) / 2
            for ln in linhas:
                lw = d.textlength(ln, font=fb)
                d.text(((W - lw) / 2, ty), ln, font=fb, fill=e.escuro)
                ty += int(fb.size * 1.2)


def _tique(d, cx, cy, cor, escala=1.0, largura=7):
    d.line([(cx - 14 * escala, cy), (cx - 4 * escala, cy + 10 * escala), (cx + 15 * escala, cy - 11 * escala)],
           fill=cor, width=largura)


def _mensagens(c) -> list[tuple[bool, str]]:
    """itens 'C: ...' (cliente) / 'V: ...' (vendedor). Sem prefixo: alterna, começando pelo cliente."""
    msgs = []
    for k, it in enumerate(i for i in (c.get("itens") or []) if i):
        cab, _, resto = it.partition(":")
        if resto and cab.strip().upper() in ("C", "CLIENTE", "V", "VENDEDOR", "EU", "VOCÊ", "VOCE"):
            msgs.append((cab.strip().upper() not in ("C", "CLIENTE"), resto.strip()))
        else:
            msgs.append((k % 2 == 1, it.strip()))
    return msgs[:6]


def cena_chat(img, d, e, c, t):
    # cabeçalho do "WhatsApp"
    topo = 250
    d.rounded_rectangle((MARGEM - 20, topo, W - MARGEM + 20, topo + 150), radius=40, fill=(*e.escuro, 235))
    d.ellipse((MARGEM + 10, topo + 30, MARGEM + 100, topo + 120), fill=(*e.sec, 255))
    nome = limpar(c.get("rotulo") or "Cliente")
    fi = _fonte(48, "Black")
    d.text((MARGEM + 55 - d.textlength(nome[:1].upper(), font=fi) / 2, topo + 45), nome[:1].upper(), font=fi, fill=e.txt)
    d.text((MARGEM + 125, topo + 30), nome, font=_fonte(46, "ExtraBold"), fill=e.txt)
    msgs = _mensagens(c)
    n = max(1, len(msgs))
    passo = max(0.9, (c.get("_dur", 6) - 1.0) / n)
    status = "digitando..." if any(0 < t - (0.4 + passo * k) < 0.55 and v for k, (v, _) in enumerate(msgs)) else "online"
    d.text((MARGEM + 125, topo + 86), status, font=_fonte(32, "Medium"), fill=(*e.txt, 190))
    if c.get("titulo"):
        p = sai(_prog(t, 0.0, 0.4))
        _texto_centro(d, c["titulo"], _fonte(52, "Black"), topo + 175, e.txt, alfa=255 * p)
    fonte = _fonte(52, "Bold")
    alturas, visiveis = [], []
    for k, (vend, txt) in enumerate(msgs):
        ini = 0.4 + passo * k + (0.55 if vend else 0)
        if t >= ini - 0.55:
            visiveis.append((k, vend, txt, ini))
            alturas.append(len(_linhas(d, txt, fonte, 760 - 80)) * int(fonte.size * 1.2) + 70 + 26)
    y0 = topo + 280
    sobra = sum(alturas) - (Y_LEGENDA - 60 - y0)
    y = y0 - max(0, sobra)  # rola a conversa para cima quando enche
    for (k, vend, txt, ini), alt in zip(visiveis, alturas):
        if t < ini:  # "digitando" antes da resposta do vendedor
            x = W - MARGEM - 200
            if y > y0 - 100:
                d.rounded_rectangle((x, y, W - MARGEM, y + 96), radius=40, fill=(*e.dest, 230))
                for j in range(3):
                    a = 0.5 + 0.5 * math.sin(t * 9 - j)
                    d.ellipse((x + 50 + j * 40, y + 38, x + 70 + j * 40, y + 58), fill=(*e.escuro, int(120 + 135 * a)))
            y += 96 + 26
            continue
        if y + alt > y0 - 40:
            cor = (*e.dest, 245) if vend else (255, 255, 255, 240)
            _balao(d, MARGEM, y, 780, txt, fonte, cor, e.escuro, vend, _prog(t, ini, 0.35))
            if vend and t > ini + 0.4:
                _tique(d, W - MARGEM - 62, y + alt - 60, (*e.sec, 255), 0.8, 5)
                _tique(d, W - MARGEM - 44, y + alt - 60, (*e.sec, 255), 0.8, 5)
        y += alt


def cena_ligacao(img, d, e, c, t):
    cx, cy = W // 2, 640
    for k in range(3):  # ondas saindo do avatar
        fase = (t * 0.9 + k / 3) % 1
        r = 170 + 230 * fase
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(*e.txt, int(120 * (1 - fase))), width=6)
    s = mola(_prog(t, 0.0, 0.5))
    r = 170 * max(0.05, s)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*e.sec, 255))
    ini = limpar(c.get("rotulo") or "Cliente")[:1].upper()
    fi = _fonte(150, "Black")
    d.text((cx - d.textlength(ini, font=fi) / 2, cy - 105), ini, font=fi, fill=e.txt)
    nome = limpar(c.get("rotulo") or "Cliente")
    _texto_centro(d, nome, _fonte(60, "ExtraBold"), cy + 230, e.txt)
    seg = int(max(0, t - 0.6))
    _texto_centro(d, "chamando..." if t < 0.6 else f"00:{seg:02d}", _fonte(40, "Medium"), cy + 310, e.txt, alfa=200)
    if t > 0.6:  # onda de voz
        base = cy + 420
        for k in range(24):
            a = abs(math.sin(t * 7 + k * 0.7)) * (0.4 + 0.6 * abs(math.sin(k * 1.3 + t * 2)))
            hgt = 12 + 70 * a
            x = MARGEM + 40 + k * ((W - 2 * MARGEM - 80) / 23)
            d.rounded_rectangle((x - 7, base - hgt / 2, x + 7, base + hgt / 2), radius=7, fill=(*e.dest, 230))
    p = sai(_prog(t, 0.9, 0.5))
    y = _texto_centro(d, f"“{limpar(c.get('titulo', ''))}”" if c.get("titulo") else "", _fonte(60, "Black"),
                      cy + 520 + int(30 * (1 - p)), e.txt, alfa=255 * p)
    if c.get("texto") and y < Y_LEGENDA - 120:
        _legenda(d, e, c["texto"], t, 1.4, y + 20)


def cena_quiz(img, d, e, c, t):
    y = _titulo_topo(d, e, c, t, 360) + 50
    opcoes = [i for i in (c.get("itens") or []) if i][:4]
    certo = (c.get("rotulo") or "A").strip().upper()[:1]
    idx_certo = max(0, min(len(opcoes) - 1, ord(certo) - ord("A"))) if opcoes else 0
    dur = c.get("_dur", 6)
    inicio_conta = 0.5 + 0.3 * len(opcoes)
    revela = min(max(inicio_conta + 1.5, dur - 1.6), inicio_conta + 3.0)
    fonte = _fonte(50, "Bold")
    for k, op in enumerate(opcoes):
        p = sai(_prog(t, 0.4 + 0.3 * k, 0.4))
        if p <= 0:
            continue
        letra = chr(ord("A") + k)
        texto = op.split(")", 1)[1].strip() if op[:2].upper() == f"{letra})" else op
        alt = max(140, _caixa_texto(d, texto, fonte, W - 2 * MARGEM - 250) + 56)
        rv = _prog(t, revela, 0.35)
        if rv > 0 and k == idx_certo:
            fundo = (40, 190, 110, 255)
        elif rv > 0:
            fundo = (*e.txt, int(28 - 14 * rv))
        else:
            fundo = (*e.txt, 34)
        x0 = MARGEM + int(100 * (1 - p))
        esc = 1 + (0.04 * math.sin(rv * math.pi) if k == idx_certo else 0)
        d.rounded_rectangle((x0 - 10 * (esc - 1) * 50, y, W - MARGEM + 10 * (esc - 1) * 50, y + alt), radius=34,
                            fill=fundo)
        d.ellipse((x0 + 26, y + alt / 2 - 42, x0 + 110, y + alt / 2 + 42), fill=(*e.dest, 255))
        fl = _fonte(48, "Black")
        d.text((x0 + 68 - d.textlength(letra, font=fl) / 2, y + alt / 2 - 30), letra, font=fl, fill=e.escuro)
        ty = y + (alt - _caixa_texto(d, texto, fonte, W - 2 * MARGEM - 250)) / 2
        alfa = 255 if rv <= 0 or k == idx_certo else int(255 - 150 * rv)
        for ln in _linhas(d, texto, fonte, W - 2 * MARGEM - 250):
            d.text((x0 + 140, ty), ln, font=fonte, fill=(*e.txt, alfa))
            ty += int(fonte.size * 1.15)
        if rv > 0.5 and k == idx_certo:
            _tique(d, W - MARGEM - 70, y + alt / 2, (255, 255, 255), 1.6, 10)
        y += alt + 24
    # contagem 3-2-1 até revelar
    if inicio_conta <= t < revela:
        resta = revela - t
        n = int(math.ceil(resta / ((revela - inicio_conta) / 3)))
        cx, cy = W // 2, min(y + 150, Y_LEGENDA - 150)
        frac = _lim(resta / (revela - inicio_conta))
        d.ellipse((cx - 90, cy - 90, cx + 90, cy + 90), outline=(*e.txt, 60), width=14)
        d.arc((cx - 90, cy - 90, cx + 90, cy + 90), -90, -90 + 360 * frac, fill=e.dest, width=14)
        fn = _fonte(96, "Black")
        d.text((cx - d.textlength(str(n), font=fn) / 2, cy - 62), str(max(1, n)), font=fn, fill=e.txt)
    elif t < inicio_conta and opcoes:
        _texto_centro(d, "Comenta sua resposta!", _fonte(40, "ExtraBold"), min(y + 60, Y_LEGENDA - 100), e.dest,
                      alfa=255 * _prog(t, 0.4 + 0.3 * len(opcoes), 0.3))


def _barras(c) -> list[tuple[str, float, str]]:
    out = []
    for it in (c.get("itens") or [])[:5]:
        rot, _, val = it.rpartition(":")
        pre, v, suf, dec = _valor_numero(val if rot else it)
        out.append(((rot or it).strip(), v, suf.strip()))
    return out


def cena_grafico(img, d, e, c, t):
    y = _titulo_topo(d, e, c, t, 400) + 80
    barras = _barras(c)
    if not barras:
        return cena_frase(img, d, e, c, t)
    maior = max(v for _, v, _ in barras) or 1
    larg = W - 2 * MARGEM
    fonte_r, fonte_v = _fonte(44, "Bold"), _fonte(54, "Black")
    for k, (rot, v, suf) in enumerate(barras):
        p = _prog(t, 0.5 + 0.35 * k, 0.9)
        if p <= 0:
            continue
        d.text((MARGEM, y), limpar(rot), font=fonte_r, fill=(*e.txt, int(255 * _lim(p * 3))))
        y += 62
        cheio = larg * 0.78 * (v / maior) * sai(p)
        cor = e.dest if v == maior else (*e.txt[:3],)
        d.rounded_rectangle((MARGEM, y, MARGEM + larg * 0.78, y + 64), radius=32, fill=(*e.txt, 30))
        if cheio > 20:
            d.rounded_rectangle((MARGEM, y, MARGEM + cheio, y + 64), radius=32, fill=(*cor, 245))
        val = f"{_fmt(v * sai(p), 0 if v == int(v) else 1)}{suf}"
        d.text((MARGEM + cheio + 24, y + 2), val, font=fonte_v, fill=e.txt)
        y += 64 + 46
    _legenda(d, e, c.get("texto", ""), t, 0.8 + 0.35 * len(barras), min(y + 20, Y_LEGENDA - 140))


def cena_fluxo(img, d, e, c, t):
    """Etapas ligadas por uma linha; um pulso de luz (o sinal) corre de uma para a outra e cada uma acende."""
    y0 = _titulo_topo(d, e, c, t, 330) + 50
    nos = []
    for it in [i for i in (c.get("itens") or []) if i][:5]:
        nome, _, desc = it.partition(":")
        nos.append((limpar(nome.strip()), limpar(desc.strip())))
    if not nos:
        return cena_frase(img, d, e, c, t)
    n = len(nos)
    espaco = (Y_LEGENDA - 80 - y0) / n
    alt = min(190, espaco - 40)
    dur = c.get("_dur", 6)
    passo = max(0.6, (dur - 1.2) / n)
    xl = MARGEM + 70  # eixo da linha
    centros = [y0 + k * espaco + alt / 2 for k in range(n)]
    # linha de fundo e linha "acesa" até onde o sinal chegou
    if n > 1:
        d.line([(xl, centros[0]), (xl, centros[-1])], fill=(*e.txt, 50), width=10)
        prog = _lim((t - 0.5) / (passo * (n - 1))) if n > 1 else 1
        ya = centros[0] + (centros[-1] - centros[0]) * prog
        d.line([(xl, centros[0]), (xl, ya)], fill=(*e.dest, 255), width=10)
        for k in range(3):  # pulsos correndo
            f = ((t * 0.8 + k / 3) % 1)
            yp = centros[0] + (ya - centros[0]) * f
            d.ellipse((xl - 14, yp - 14, xl + 14, yp + 14), fill=(255, 255, 255, int(220 * (1 - f * 0.6))))
    fn, fd = _fonte(54, "Black"), _fonte(38, "Medium")
    for k, (nome, desc) in enumerate(nos):
        ini = 0.3 + passo * k
        p = sai(_prog(t, ini, 0.45))
        if p <= 0:
            continue
        cy = centros[k]
        aceso = t >= 0.5 + passo * k
        s = mola(_prog(t, ini, 0.4))
        r = 46 * s
        d.ellipse((xl - r, cy - r, xl + r, cy + r), fill=(*(e.dest if aceso else e.sec), 255))
        fnum = _fonte(44, "Black")
        num = str(k + 1)
        if s > 0.5:
            d.text((xl - d.textlength(num, font=fnum) / 2, cy - 30), num, font=fnum, fill=e.escuro)
        x0 = xl + 90 + int(80 * (1 - p))
        d.rounded_rectangle((x0, cy - alt / 2, W - MARGEM, cy + alt / 2), radius=32,
                            fill=(*e.txt, int((48 if aceso else 26) * p)))
        largura = W - MARGEM - x0 - 50
        linhas_d = _linhas(d, desc, fd, largura)[:2] if desc else []
        bloco = fn.size * 1.1 + len(linhas_d) * fd.size * 1.2
        ty = cy - bloco / 2
        d.text((x0 + 30, ty), nome, font=fn, fill=(*(e.dest if aceso else e.txt), int(255 * p)))
        ty += fn.size * 1.1
        for ln in linhas_d:
            d.text((x0 + 30, ty), ln, font=fd, fill=(*e.txt, int(225 * p)))
            ty += fd.size * 1.2


# ----------------------------------------------------------------------
# cartoon: a internet dentro de casa
# ----------------------------------------------------------------------
def _aparelho(d, e, tipo, x, y, ok, p):
    """Desenha celular/TV/notebook com o sinalzinho de conectado (ok=True) ou sem sinal."""
    if p <= 0:
        return
    s = mola(p)
    esc = (40, 44, 56)
    if tipo == "tv":
        w, h = 230 * s, 140 * s
        d.rounded_rectangle((x - w / 2, y - h / 2, x + w / 2, y + h / 2), radius=12, fill=esc)
        d.rounded_rectangle((x - w / 2 + 12, y - h / 2 + 12, x + w / 2 - 12, y + h / 2 - 12), radius=6,
                            fill=(*(e.sec if ok else (70, 70, 80)), 255))
        d.rectangle((x - 30, y + h / 2, x + 30, y + h / 2 + 30), fill=esc)
    elif tipo == "notebook":
        w, h = 200 * s, 120 * s
        d.rounded_rectangle((x - w / 2, y - h, x + w / 2, y), radius=10, fill=esc)
        d.rounded_rectangle((x - w / 2 + 10, y - h + 10, x + w / 2 - 10, y - 8), radius=4,
                            fill=(*(e.sec if ok else (70, 70, 80)), 255))
        d.rounded_rectangle((x - w / 2 - 30, y, x + w / 2 + 30, y + 18), radius=8, fill=(90, 96, 110))
    else:  # celular
        w, h = 80 * s, 150 * s
        d.rounded_rectangle((x - w / 2, y - h / 2, x + w / 2, y + h / 2), radius=16, fill=esc)
        d.rounded_rectangle((x - w / 2 + 7, y - h / 2 + 14, x + w / 2 - 7, y + h / 2 - 14), radius=8,
                            fill=(*(e.sec if ok else (70, 70, 80)), 255))
    # selo de sinal
    bx, by = x + 70 * s, y - 95 * s
    cor = (40, 190, 110) if ok else (220, 60, 70)
    d.ellipse((bx - 30, by - 30, bx + 30, by + 30), fill=(*cor, 255))
    if ok:
        _tique(d, bx, by, (255, 255, 255), 1.0, 7)
    else:
        d.line([(bx - 12, by - 12), (bx + 12, by + 12)], fill=(255, 255, 255), width=7)
        d.line([(bx - 12, by + 12), (bx + 12, by - 12)], fill=(255, 255, 255), width=7)


def _rotulo_peca(d, e, texto, x, y, p):
    if p <= 0:
        return
    f = _fonte(32, "Black")
    tw = d.textlength(texto, font=f)
    d.rounded_rectangle((x - tw / 2 - 16, y - 4, x + tw / 2 + 16, y + 42), radius=20,
                        fill=(*e.escuro, int(230 * p)))
    d.text((x - tw / 2, y), texto, font=f, fill=(*e.dest, int(255 * p)))


def cena_casa(img, d, e, c, t):
    modo = (c.get("rotulo") or "caminho").strip().lower()
    modo = {"2.4x5": "frequencias", "frequência": "frequencias", "frequencia": "frequencias"}.get(modo, modo)
    if c.get("titulo"):
        _texto_centro(d, c["titulo"], _fonte(60, "Black"), 250, e.txt, alfa=255 * sai(_prog(t, 0, 0.4)))
    # casa
    x0, x1, yt, yb = 170, W - 70, 760, Y_LEGENDA - 90
    pc = sai(_prog(t, 0.0, 0.5))
    parede = (246, 240, 228)
    d.polygon([(x0 - 40, yt), ((x0 + x1) / 2, yt - 250 * pc), (x1 + 40, yt)], fill=(*e.pri, 255))  # telhado
    d.rectangle((x0, yt, x1, yb), fill=(*parede, 255))
    d.rectangle((x0, yb - 26, x1, yb), fill=(196, 160, 120))  # chão
    d.rectangle(((x0 + x1) / 2 - 8, yt, (x0 + x1) / 2 + 8, yb - 260), fill=(214, 206, 192))  # parede do meio
    # poste e fibra
    px = 70
    d.rectangle((px - 12, 560, px + 12, yb), fill=(120, 110, 100))
    d.rectangle((px - 50, 570, px + 50, 590), fill=(120, 110, 100))
    onu = (x0 + 90, yb - 170)
    pontos = [(px, 580), (x0 - 10, 680), (x0 + 30, 800), onu]
    pf = _prog(t, 0.3, 0.8)
    d.line(pontos, fill=(30, 30, 30), width=8, joint="curve")
    for k in range(3):  # luz correndo na fibra
        f = (t * 0.9 + k / 3) % 1
        seg = f * (len(pontos) - 1)
        i = min(int(seg), len(pontos) - 2)
        fr = seg - i
        lx = pontos[i][0] + (pontos[i + 1][0] - pontos[i][0]) * fr
        ly = pontos[i][1] + (pontos[i + 1][1] - pontos[i][1]) * fr
        if pf > 0:
            d.ellipse((lx - 12, ly - 12, lx + 12, ly + 12), fill=(*e.dest, int(255 * pf)))
    _rotulo_peca(d, e, "FIBRA", px + 60, 600, pf)
    # ONU (caixinha com luzes)
    po = mola(_prog(t, 0.7, 0.4))
    if po > 0:
        d.rounded_rectangle((onu[0] - 60, onu[1] - 40, onu[0] + 60, onu[1] + 40), radius=12, fill=(250, 250, 250),
                            outline=(160, 160, 170), width=4)
        for k in range(4):
            aceso = int(t * 4 + k) % 3 != 0
            d.ellipse((onu[0] - 42 + k * 26, onu[1] - 8, onu[0] - 28 + k * 26, onu[1] + 6),
                      fill=(40, 200, 110) if aceso else (120, 130, 120))
        _rotulo_peca(d, e, "ONU", onu[0], onu[1] + 52, po)
    # roteador: posição depende do modo
    if modo == "ruim":
        rt = (x0 + 110, yb - 330)  # escondido no armário do canto
        alcance = 300
    else:
        rt = ((x0 + x1) / 2, yt + 170)  # no alto e no meio da casa
        alcance = 640
    pr = mola(_prog(t, 1.0, 0.4))
    d.line([onu, (onu[0], rt[1] + 40), (rt[0], rt[1] + 40)] if modo != "ruim" else [onu, rt],
           fill=(90, 90, 100), width=6)
    if modo == "ruim":  # armário na frente do roteador
        d.rectangle((x0 + 20, yb - 420, x0 + 210, yb - 220), fill=(150, 105, 70))
        d.rectangle((x0 + 30, yb - 410, x0 + 200, yb - 230), outline=(120, 80, 50), width=6)
    if pr > 0:
        d.rounded_rectangle((rt[0] - 80, rt[1], rt[0] + 80, rt[1] + 50), radius=14, fill=(35, 38, 48))
        for dx in (-50, 50):
            d.line([(rt[0] + dx, rt[1]), (rt[0] + dx * 1.3, rt[1] - 70 * pr)], fill=(35, 38, 48), width=10)
        for k in range(3):
            d.ellipse((rt[0] - 40 + k * 30, rt[1] + 20, rt[0] - 28 + k * 30, rt[1] + 32),
                      fill=(80, 220, 255) if int(t * 5 + k) % 2 else (60, 90, 110))
        _rotulo_peca(d, e, "ROTEADOR", rt[0] if modo != "ruim" else x0 + 115, rt[1] - 130 if modo != "ruim" else yb - 480, pr)
    # ondas de Wi-Fi
    if t > 1.3:
        faixas = [(alcance, e.sec, 1.0)]
        if modo == "frequencias":
            faixas = [(700, e.sec, 0.7), (380, e.dest, 1.4)]  # 2.4 GHz vai longe; 5 GHz mais rápido e mais curto
        for raio, cor, vel in faixas:
            for k in range(3):
                f = ((t - 1.3) * 0.55 * vel + k / 3) % 1
                r = 40 + raio * f
                d.arc((rt[0] - r, rt[1] + 25 - r, rt[0] + r, rt[1] + 25 + r), 200, 340,
                      fill=(*cor, int(230 * (1 - f))), width=10)
                d.arc((rt[0] - r, rt[1] + 25 - r, rt[0] + r, rt[1] + 25 + r), 20, 160,
                      fill=(*cor, int(150 * (1 - f))), width=8)
        if modo == "frequencias":
            fl = _fonte(36, "Black")
            for k, (txt, cor) in enumerate((("2.4 GHz: vai mais longe", e.sec), ("5 GHz: mais rápido, mais perto", e.dest))):
                tw = d.textlength(txt, font=fl)
                yy = 340 + k * 56
                d.rounded_rectangle(((W - tw) / 2 - 18, yy - 6, (W + tw) / 2 + 18, yy + 46), radius=22,
                                    fill=(*e.escuro, 220))
                d.text(((W - tw) / 2, yy), txt, font=fl, fill=cor)
    # aparelhos (conectam quando a onda chega)
    aparelhos = [("celular", x1 - 120, yt + 200), ("tv", x1 - 170, yb - 230), ("notebook", (x0 + x1) / 2 + 40,
                                                                                   yb - 40)]
    for k, (tipo, ax, ay) in enumerate(aparelhos):
        dist = math.hypot(ax - rt[0], ay - rt[1])
        ok = dist < alcance + (0 if modo != "frequencias" else 60)
        chega = 1.3 + dist / 600
        _aparelho(d, e, tipo, ax, ay, ok and t > chega, _prog(t, 0.6 + 0.2 * k, 0.4))


# ----------------------------------------------------------------------
# personagens 2D
# ----------------------------------------------------------------------
EMOCOES = ("neutro", "bravo", "feliz", "pensativo", "triste", "surpreso")
PELES = [(241, 194, 160), (198, 134, 96), (141, 85, 54), (224, 172, 130)]
CABELOS = [(40, 28, 22), (90, 56, 30), (20, 20, 20), (150, 100, 50)]


def _falas_personagens(c) -> list[tuple[bool, str, str]]:
    """itens 'C(bravo): ...' / 'V: ...' / 'V(feliz): ...' -> (é_vendedor, emoção, texto)."""
    import re as _re
    out = []
    for k, it in enumerate(i for i in (c.get("itens") or []) if i):
        m = _re.match(r"\s*(C|V|CLIENTE|VENDEDOR)\s*(?:\(([^)]*)\))?\s*:\s*(.+)", it, _re.IGNORECASE)
        if m:
            vend = m.group(1).upper().startswith("V")
            emo = (m.group(2) or "").strip().lower()
            out.append((vend, emo if emo in EMOCOES else ("neutro" if vend else ""), m.group(3).strip()))
        else:
            out.append((k % 2 == 1, "", it.strip()))
    return out[:6]


def _personagem(d, e, cx, base, emo, falando, t, vendedor, semente):
    """Desenha um personagem 2D simples (busto) virado para o centro."""
    rnd = random.Random(semente)
    pele, cabelo = rnd.choice(PELES), rnd.choice(CABELOS)
    camisa = e.dest if vendedor else _mistura(e.sec, (255, 255, 255), 0.25)
    tremor = int(6 * math.sin(t * 40)) if emo == "bravo" else 0
    respira = 4 * math.sin(t * 2.4 + semente)
    cx = cx + tremor
    # corpo
    d.rounded_rectangle((cx - 170, base - 230 + respira, cx + 170, base + 120), radius=110, fill=(*camisa, 255))
    d.polygon([(cx - 40, base - 225 + respira), (cx + 40, base - 225 + respira), (cx, base - 160 + respira)],
              fill=(*pele, 255))  # gola em V
    # pescoço e cabeça
    d.rectangle((cx - 34, base - 270, cx + 34, base - 215), fill=(*pele, 255))
    hy = base - 390 + respira * 0.5
    r = 120
    rosto = _mistura(pele, (230, 60, 50), 0.35 + 0.15 * math.sin(t * 8)) if emo == "bravo" else pele
    d.ellipse((cx - r, hy - r, cx + r, hy + r), fill=(*rosto, 255))
    # cabelo
    if semente % 2:
        d.chord((cx - r - 6, hy - r - 14, cx + r + 6, hy + r - 110), 180, 360, fill=(*cabelo, 255))
    else:
        d.chord((cx - r - 4, hy - r - 10, cx + r + 4, hy + r - 120), 170, 370, fill=(*cabelo, 255))
        d.ellipse((cx - r - 10, hy - 60, cx - r + 34, hy + 50), fill=(*cabelo, 255))
        d.ellipse((cx + r - 34, hy - 60, cx + r + 10, hy + 50), fill=(*cabelo, 255))
    # fone de atendimento (vendedor)
    if vendedor:
        d.arc((cx - r - 14, hy - r - 14, cx + r + 14, hy + r), 190, 350, fill=(*e.escuro, 255), width=14)
        d.rounded_rectangle((cx - r - 26, hy - 20, cx - r + 6, hy + 50), radius=12, fill=(*e.escuro, 255))
        d.line([(cx - r - 10, hy + 40), (cx - 40, hy + 85)], fill=(*e.escuro, 255), width=8)
        d.ellipse((cx - 52, hy + 75, cx - 30, hy + 97), fill=(*e.escuro, 255))
    # olhos (piscam)
    pisca = (t * 1.0 + semente * 0.37) % 3.2 < 0.12
    ey = hy - 10
    for dx in (-44, 44):
        if pisca:
            d.line([(cx + dx - 14, ey), (cx + dx + 14, ey)], fill=(30, 30, 30), width=6)
        elif emo == "feliz":
            d.arc((cx + dx - 16, ey - 10, cx + dx + 16, ey + 18), 200, 340, fill=(30, 30, 30), width=7)
        else:
            rr = 17 if emo == "surpreso" else 13
            d.ellipse((cx + dx - rr, ey - rr, cx + dx + rr, ey + rr), fill=(30, 30, 30))
            d.ellipse((cx + dx - 4, ey - 8, cx + dx + 3, ey - 1), fill=(255, 255, 255))
    # sobrancelhas
    by = ey - 38
    for lado in (-1, 1):
        x1, x2 = cx + lado * 22, cx + lado * 66
        if emo == "bravo":
            d.line([(x1, by + 12), (x2, by - 8)], fill=(*cabelo, 255), width=11)
        elif emo in ("triste", "pensativo"):
            d.line([(x1, by - 8), (x2, by + 8)], fill=(*cabelo, 255), width=9)
        elif emo == "surpreso":
            d.arc((min(x1, x2), by - 24, max(x1, x2), by + 4), 200, 340, fill=(*cabelo, 255), width=9)
        else:
            d.line([(x1, by), (x2, by - 2)], fill=(*cabelo, 255), width=9)
    # boca (abre e fecha quando fala)
    my = hy + 52
    abre = (0.5 + 0.5 * math.sin(t * 22)) if falando else 0
    if falando and abre > 0.15:
        h = 10 + 26 * abre
        d.ellipse((cx - 26, my - h / 2, cx + 26, my + h / 2), fill=(110, 30, 40))
    elif emo == "feliz":
        d.chord((cx - 42, my - 30, cx + 42, my + 26), 0, 180, fill=(110, 30, 40))
    elif emo in ("bravo", "triste"):
        d.arc((cx - 36, my, cx + 36, my + 40), 200, 340, fill=(90, 30, 30), width=8)
    elif emo == "surpreso":
        d.ellipse((cx - 16, my - 14, cx + 16, my + 18), fill=(110, 30, 40))
    else:
        d.line([(cx - 28, my + 6), (cx + 28, my + 6)], fill=(90, 30, 30), width=7)
    if emo == "feliz":  # bochechas
        d.ellipse((cx - 92, hy + 18, cx - 56, hy + 44), fill=(240, 120, 120, 120))
        d.ellipse((cx + 56, hy + 18, cx + 92, hy + 44), fill=(240, 120, 120, 120))
    if emo == "bravo":  # fumacinha de raiva
        for k in range(2):
            f = (t * 1.2 + k * 0.5) % 1
            sx = cx + (-1 if k else 1) * (r + 10)
            sy = hy - r - 20 - 90 * f
            rr = 18 + 22 * f
            d.ellipse((sx - rr, sy - rr, sx + rr, sy + rr), fill=(255, 255, 255, int(160 * (1 - f))))
    if emo == "pensativo":
        for k, rr in enumerate((10, 16, 24)):
            d.ellipse((cx + r + 10 + k * 30 - rr, hy - r - k * 34 - rr, cx + r + 10 + k * 30 + rr,
                       hy - r - k * 34 + rr), fill=(255, 255, 255, 200))
    # rótulo
    rot = "VENDEDOR" if vendedor else "CLIENTE"
    fr = _fonte(30, "Black")
    tw = d.textlength(rot, font=fr)
    d.rounded_rectangle((cx - tw / 2 - 20, base + 20, cx + tw / 2 + 20, base + 70), radius=22,
                        fill=(*(e.dest if vendedor else e.txt), 235))
    d.text((cx - tw / 2, base + 26), rot, font=fr, fill=e.escuro)


def cena_personagens(img, d, e, c, t):
    falas = _falas_personagens(c)
    if not falas:
        return cena_frase(img, d, e, c, t)
    dur = c.get("_dur", 6)
    n = len(falas)
    passo = max(1.0, (dur - 0.6) / n)
    atual = min(n - 1, int(max(0, t - 0.3) / passo))
    # emoção de cada um = a última que ele mostrou até agora
    emo_c, emo_v = "neutro", "neutro"
    for k in range(atual + 1):
        vend, emo, _ = falas[k]
        if vend:
            emo_v = emo or emo_v
        else:
            emo_c = emo or emo_c
    vend_fala, _, texto = falas[atual]
    base = Y_LEGENDA - 140
    xc, xv = 290, W - 290
    _personagem(d, e, xc, base, emo_c, not vend_fala and t > 0.3, t, False, 3)
    _personagem(d, e, xv, base, emo_v, vend_fala and t > 0.3, t, True, 6)
    if c.get("titulo"):
        p = sai(_prog(t, 0.0, 0.4))
        _texto_centro(d, c["titulo"], _fonte(56, "Black"), 250, e.txt, alfa=255 * p)
    # balão de quem fala, com rabinho apontando para a pessoa
    ini = 0.3 + passo * atual
    p = _prog(t, ini, 0.35)
    if p > 0:
        fonte = _fonte(52, "Bold")
        largura = 820
        linhas = _linhas(d, texto, fonte, largura - 80)[:4]
        alt = len(linhas) * int(fonte.size * 1.2) + 70
        y = base - 560 - alt
        cor = (*e.dest, 250) if vend_fala else (255, 255, 255, 245)
        _balao(d, MARGEM, y, largura, texto, fonte, cor, e.escuro, vend_fala, p)
        if p > 0.5:
            px = xv if vend_fala else xc
            d.polygon([(px - 30, y + alt - 4), (px + 30, y + alt - 4), (px + (-40 if vend_fala else 40), y + alt + 50)],
                      fill=cor)


# ----------------------------------------------------------------------
# legenda dinâmica (a fala do locutor, palavra por palavra)
# ----------------------------------------------------------------------
def tempos_palavras(fala: str, inicio: float, duracao: float) -> list[tuple[str, float, float]]:
    """Distribui as palavras da fala no tempo da voz (palavra maior = mais tempo)."""
    import re as _re
    texto = _re.sub(r"\bÉ dez\b", "E10", fala or "", flags=_re.IGNORECASE)
    palavras = [p for p in texto.split() if p]
    if not palavras or duracao <= 0:
        return []
    pesos = [len(p) + 3 for p in palavras]
    total, t, out = sum(pesos), inicio, []
    for p, w in zip(palavras, pesos):
        dt = duracao * 0.97 * w / total
        out.append((p, t, t + dt))
        t += dt
    return out


def _grupos(palavras: list, max_chars: int = 18) -> list[list[int]]:
    grupos, atual, n = [], [], 0
    for i, (p, _, _) in enumerate(palavras):
        if atual and (n + len(p) > max_chars or len(atual) >= 3 or palavras[i - 1][0][-1:] in ".!?,"):
            grupos.append(atual)
            atual, n = [], 0
        atual.append(i)
        n += len(p) + 1
    if atual:
        grupos.append(atual)
    return grupos


def legenda_falada(d, e: Estilo, palavras: list, t: float) -> None:
    if not palavras or t < palavras[0][1] - 0.05 or t > palavras[-1][2] + 0.3:
        return
    atual = max((i for i, (_, ini, _) in enumerate(palavras) if ini <= t), default=0)
    grupo = next((g for g in _grupos(palavras) if atual in g), [])
    if not grupo:
        return
    fonte = _fonte(70, "Black")
    textos = [limpar(palavras[i][0]).upper() for i in grupo]
    larguras = [d.textlength(x, font=fonte) for x in textos]
    esp = d.textlength(" ", font=fonte)
    total = sum(larguras) + esp * (len(textos) - 1)
    if total > W - 2 * MARGEM:  # palavra enorme: diminui
        fonte = _fonte(int(70 * (W - 2 * MARGEM) / total), "Black")
        larguras = [d.textlength(x, font=fonte) for x in textos]
        esp = d.textlength(" ", font=fonte)
        total = sum(larguras) + esp * (len(textos) - 1)
    x = (W - total) / 2
    y = Y_LEGENDA
    d.rounded_rectangle((x - 36, y - 22, x + total + 36, y + fonte.size + 30), radius=30, fill=(0, 0, 0, 150))
    for i, txt, lw in zip(grupo, textos, larguras):
        ativa = i == atual
        pop = mola(_prog(t, palavras[i][1], 0.18)) if ativa else 1
        dy = int(10 * (1 - pop))
        if ativa:
            d.rounded_rectangle((x - 10, y - 8 + dy, x + lw + 10, y + fonte.size + 14 + dy), radius=16,
                                fill=(*e.dest, 255))
        d.text((x, y + dy), txt, font=fonte, fill=e.escuro if ativa else (255, 255, 255))
        x += lw + esp


CENAS = {"gancho": cena_gancho, "numero": cena_numero, "lista": cena_lista, "etapas": cena_etapas,
         "objecao": cena_objecao, "comparacao": cena_comparacao, "historia": cena_historia, "frase": cena_frase,
         "cta": cena_cta, "chat": cena_chat, "ligacao": cena_ligacao, "quiz": cena_quiz, "grafico": cena_grafico,
         "fluxo": cena_fluxo, "personagens": cena_personagens, "casa": cena_casa}


# ----------------------------------------------------------------------
# render
# ----------------------------------------------------------------------
def _punch(img: Image.Image, t: float) -> Image.Image:
    """Entrada da cena com zoom rápido (dá ritmo de edição)."""
    if t >= 0.22:
        return img
    z = 1.0 + 0.07 * (1 - sai(t / 0.22))
    fw, fh = int(W * z), int(H * z)
    grande = img.resize((fw, fh), Image.BILINEAR)
    return grande.crop(((fw - W) // 2, (fh - H) // 2, (fw - W) // 2 + W, (fh - H) // 2 + H))


def efeitos_da_cena(cena: dict, dur: float) -> list[tuple[float, str]]:
    """Efeitos sonoros no mesmo tempo das animações da cena (segundos a partir do início dela)."""
    tipo, itens = cena.get("tipo", ""), [i for i in (cena.get("itens") or []) if i]
    if tipo == "gancho":
        ev = [(0.0, "impacto")]
    elif tipo == "chat":
        msgs = _mensagens(cena)
        passo = max(0.9, (dur - 1.0) / max(1, len(msgs)))
        ev = [(0.4 + passo * k + (0.55 if v else 0), "pop") for k, (v, _) in enumerate(msgs)]
    elif tipo == "quiz":
        n = len(itens[:4])
        conta = 0.5 + 0.3 * n
        revela = min(max(conta + 1.5, dur - 1.6), conta + 3.0)
        ev = [(0.4 + 0.3 * k, "pop") for k in range(n)] + [(conta + (revela - conta) * k / 3, "tique") for k in range(3)]
        ev += [(revela, "ding")]
    elif tipo == "lista":
        ev = [(0.7 + 0.45 * k, "pop") for k in range(len(itens[:5]))]
    elif tipo == "etapas":
        ev = [(0.3 + 0.15 * k, "pop") for k in range(len(itens[:5]))]
    elif tipo == "fluxo":
        n = max(1, len(itens[:5]))
        ev = [(0.3 + max(0.6, (dur - 1.2) / n) * k, "pop") for k in range(n)]
    elif tipo == "numero":
        ev = [(0.55, "subida"), (1.45, "ding")]
    elif tipo == "grafico":
        ev = [(0.5 + 0.35 * k, "pop") for k in range(len(itens[:5]))]
    elif tipo == "comparacao":
        ev = [(0.45, "erro"), (1.35, "ding")]
    elif tipo == "objecao":
        ev = [(0.4, "pop"), (1.3, "pop")]
    elif tipo == "ligacao":
        ev = [(0.0, "toque")]
    elif tipo == "casa":
        ev = [(0.6, "erro" if cena.get("rotulo") == "ruim" else "pop")]
    elif tipo == "cta":
        ev = [(0.0, "impacto"), (0.9, "pop")]
    else:
        ev = [(0.15, "pop")] if cena.get("_img") == "recorte" else []
    return [(round(t, 3), n) for t, n in ev if t < dur]


def _preparar(cena: dict, semente: int, foto: Path | None, modo: str, fundo: Path | None) -> tuple[dict, Estilo, "Quadro"]:
    """Junta dados da cena + ilustração (tela cheia ou recorte) + fundo."""
    e, tipo = Estilo(), cena.get("tipo", "")
    c, tela, figura = {**cena, "_img": ""}, None, None
    if foto and Path(foto).exists() and tipo in ("gancho", "historia", "frase", "cta"):
        original = Image.open(foto)
        if modo == "recorte" and tipo in ("gancho", "frase") and original.mode == "RGBA":
            figura = _figurinha(original, W - 100, 800)
        if figura is None:
            tela = designer_cobrir(original, W, H)
        c["_img"] = "recorte" if figura else "fundo"
    borrao = Image.open(fundo).convert("RGB") if fundo and Path(fundo).exists() and tela is None and figura is None else None
    return c, e, Quadro(e, _fundo_vivo(e, semente, borrao), tela, tipo, figura, semente)


def renderizar_cena(cena: dict, duracao: float, destino: Path, inicio_global: float = 0.0, total: float = 0.0,
                    foto: Path | None = None, semente: int = 0, fala: str = "", voz_inicio: float = 0.0,
                    voz_duracao: float = 0.0, modo: str = "fundo", fundo: Path | None = None) -> Path:
    """Gera o MP4 (sem áudio) de uma cena animada. Com 'fala', desenha a legenda dinâmica no tempo da voz.

    foto = ilustração desta cena (modo 'fundo' = tela cheia; 'recorte' = personagem com fundo transparente).
    fundo = ilustração de outra cena, usada desfocada atrás das cenas que já têm o próprio desenho.
    """
    palavras = tempos_palavras(fala, voz_inicio, voz_duracao) if fala and voz_duracao else []
    c, e, q = _preparar(cena, semente, foto, modo, fundo)
    c["_dur"] = duracao
    desenhar = CENAS.get(cena.get("tipo", ""), cena_gancho)
    destino.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
         "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
         "-threads", "2", str(destino)], stdin=subprocess.PIPE)
    assert proc.stdin
    try:
        for f in range(max(1, int(round(duracao * FPS)))):
            t = f / FPS
            img, d = q.base(t, inicio_global + t, duracao)
            desenhar(img, d, e, c, t)
            legenda_falada(d, e, palavras, t)
            img = q.acabamento(img, d, inicio_global + t, total or duracao)
            proc.stdin.write(_punch(img, t).convert("RGB").tobytes())
    finally:
        proc.stdin.close()
        proc.wait()
    if proc.returncode:
        raise RuntimeError("ffmpeg falhou ao gerar a animação")
    return destino


def capa(cena: dict, destino: Path, foto: Path | None = None, modo: str = "fundo", fundo: Path | None = None) -> Path:
    """Um quadro da cena já animada (para capa/prévia no painel)."""
    c, e, q = _preparar(cena, 0, foto, modo, fundo)
    c["_dur"] = 5.0
    img, d = q.base(2.4, 4.0, 5.0)
    CENAS.get(cena.get("tipo", ""), cena_gancho)(img, d, e, c, 4.0)
    img = q.acabamento(img, d, 4.0, 8.0)
    destino.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(destino, "JPEG", quality=90)
    return destino
