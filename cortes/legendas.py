"""Textos animados do Short (formato ASS, desenhado pelo próprio ffmpeg): legenda, gancho e nome do jogo."""
from __future__ import annotations

import re
from pathlib import Path

from PIL import ImageFont

from .config import FONTE

LARG, ALT = 1080, 1920
# altura (y) de cada texto conforme o layout; embaixo de ~1550 o próprio YouTube cobre com título e botões
Y_LEGENDA = {"cheio": 1290, "fundo": 1440, "facecam": 700}
Y_GANCHO = {"cheio": 330, "fundo": 230, "facecam": 850}
Y_JOGO = {"cheio": 200, "fundo": 1590, "facecam": 1590}


def _limpo(txt: str) -> str:
    """Sem emoji (a fonte não tem) e sem os caracteres que o formato ASS usa como comando."""
    txt = re.sub(r"[{}\\\n\r]", " ", txt or "")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s.,!?;:%$#@&+\-–—()/'\"“”‘’…ºª°*=<>]", "", txt)).strip()


def _cor(hexa: str) -> str:
    h = hexa.lstrip("#") if re.fullmatch(r"#[0-9a-fA-F]{6}", hexa or "") else "FFE600"
    return f"&H{h[4:6]}{h[2:4]}{h[0:2]}&".upper()


def _t(s: float) -> str:
    cs = max(0, round(s * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def quebrar(texto: str, tamanho: int, largura: int, linhas: int) -> tuple[list[str], int]:
    """Quebra o texto em até 'linhas' linhas, diminuindo a letra se precisar."""
    while True:
        # o ASS mede a letra pela altura total da fonte; a PIL, pelo corpo: 0.82 converte uma na outra
        fonte = ImageFont.truetype(str(FONTE), max(8, round(tamanho * 0.82)))
        saida, atual = [], ""
        for p in texto.split():
            teste = f"{atual} {p}".strip()
            if atual and fonte.getlength(teste) > largura:
                saida.append(atual)
                atual = p
            else:
                atual = teste
        saida.append(atual)
        if (len(saida) <= linhas and max(fonte.getlength(x) for x in saida) <= largura) or tamanho <= 34:
            return saida, tamanho
        tamanho -= 4


def agrupar(palavras: list[dict]) -> list[list[dict]]:
    """Legenda de 1 a 3 palavras por vez: é o que dá ritmo."""
    grupos, atual = [], []
    for p in palavras:
        if atual and (len(atual) == 3 or p["inicio"] - atual[-1]["fim"] > 0.5
                      or sum(len(x["texto"]) + 1 for x in atual) + len(p["texto"]) > 17
                      or atual[-1]["texto"][-1:] in ".!?,"):
            grupos.append(atual)
            atual = []
        atual.append(p)
    return grupos + ([atual] if atual else [])


def _narradas(falas: list[dict]) -> list[dict]:
    """Reparte o tempo de cada fala do narrador entre as palavras: maior ou com pontuação demora mais."""
    saida = []
    for f in falas:
        ps = f["texto"].split()
        pesos = [len(p) + 1 + (4 if p[-1] in ".!?…" else 2 if p[-1] in ",;:" else 0) for p in ps]
        t, passo = f["inicio"], (f["fim"] - f["inicio"]) / (sum(pesos) or 1)
        for p, peso in zip(ps, pesos):
            saida.append({"inicio": t, "fim": t + peso * passo, "texto": p})
            t += peso * passo
    return saida


def eventos(palavras: list[dict], exato: bool, gancho: str, textos: list[dict], jogo: str, layout: str, cor: str,
            duracao: float, narrador: list[dict] | None = None) -> list[tuple[float, float, str, str, str]]:
    """(início, fim, estilo, comandos de entrada, texto), já no tempo do Short pronto.

    Enquanto o narrador fala, a legenda é a dele: na cor de destaque, com a palavra falada em branco."""
    ev: list[tuple[float, float, str, str, str]] = []
    cor = _cor(cor)
    if jogo := _limpo(jogo).upper():
        ev.append((0, duracao, "Jogo", f"\\an5\\pos(540,{Y_JOGO[layout]})", f"ROBLOX: {jogo[:34]}"))
    if gancho := _limpo(gancho).upper():
        linhas, tam = quebrar(gancho, 104, 900, 3)
        y = Y_GANCHO[layout]
        for i, linha in enumerate(linhas):  # uma caixa por linha, com um "pulo" na entrada
            ev.append((0, min(3.2, duracao), "Gancho",
                       f"\\an5\\pos(540,{y + i * round(tam * 1.16)})\\fs{tam}\\fscx70\\fscy70\\t(0,90,\\fscx106\\fscy106)"
                       "\\t(90,170,\\fscx100\\fscy100)", linha))
    for x in textos:
        if (txt := _limpo(x["texto"]).upper()) and 0 <= x["segundo"] < duracao - 0.4:
            linhas, tam = quebrar(txt, 92, 900, 2)
            ev.append((x["segundo"], min(duracao, x["segundo"] + 2.4), "Legenda",
                       f"\\an5\\pos(540,{Y_LEGENDA[layout]})\\fs{tam}\\fscx70\\fscy70\\t(0,100,\\fscx100\\fscy100)",
                       "\\N".join(linhas)))
    narrador = narrador or []
    livres = [p for p in palavras if not any(f["inicio"] - 0.1 < p["fim"] and p["inicio"] < f["fim"] + 0.1 for f in narrador)]
    ev += _por_palavra(livres, exato, "&HFFFFFF&", cor, layout, duracao, [f["inicio"] for f in narrador])
    for f in narrador:
        if f.get("arquivo"):
            ev += _por_palavra(_narradas([f]), True, cor, "&HFFFFFF&", layout, f["fim"] + 0.1)
        elif txt := _limpo(f["texto"]).upper():   # sem voz: o comentário inteiro, numa caixa
            linhas, tam = quebrar(txt, 76, 900, 4)
            for i, linha in enumerate(linhas):
                ev.append((f["inicio"], min(duracao, f["fim"]), "Gancho",
                           f"\\an5\\pos(540,{Y_LEGENDA[layout] + round((i - (len(linhas) - 1) / 2) * tam * 1.16)})\\fs{tam}\\fscx70\\fscy70"
                           "\\t(0,100,\\fscx100\\fscy100)", linha))
    return ev


def _por_palavra(palavras: list[dict], exato: bool, base: str, acesa: str, layout: str, duracao: float,
                 cede: list[float] | None = None) -> list[tuple]:
    """Legenda palavra por palavra. 'cede' = momentos em que outra legenda entra e esta precisa já ter saído."""
    ev = []
    grupos = agrupar([p for p in ({**p, "texto": _limpo(p["texto"]).upper()} for p in palavras) if p["texto"]])
    for i, g in enumerate(grupos):
        fim = min(g[-1]["fim"] + 0.35, grupos[i + 1][0]["inicio"] if i + 1 < len(grupos) else duracao, duracao,
                  *(t for t in cede or [] if t > g[0]["inicio"]))
        _, tam = quebrar(" ".join(p["texto"] for p in g), 122, 940, 1)
        pos = f"\\an5\\pos(540,{Y_LEGENDA[layout]})\\fs{tam}"
        entrada = pos + "\\fscx82\\fscy82\\t(0,70,\\fscx100\\fscy100)"
        if not exato:
            ev.append((g[0]["inicio"], fim, "Legenda", entrada, " ".join(p["texto"] for p in g)))
            continue
        for k, p in enumerate(g):  # a palavra falada acende
            ate = g[k + 1]["inicio"] if k + 1 < len(g) else fim
            texto = f"{{\\c{base}}}" + " ".join(f"{{\\c{acesa}}}{q['texto']}{{\\c{base}}}" if j == k else q["texto"] for j, q in enumerate(g))
            if ate - p["inicio"] > 0.01:
                ev.append((p["inicio"], ate, "Legenda", entrada if k == 0 else pos, texto))
    return ev


def escrever(ev: list, de: float, ate: float, destino: Path) -> Path:
    """Arquivo ASS só com o que aparece entre 'de' e 'ate' (cada pedaço do vídeo é montado separado)."""
    linhas = []
    for ini, fim, estilo, cmd, texto in ev:
        a, b = max(ini, de), min(fim, ate)
        if b - a < 0.01:
            continue
        if ini < de - 0.01:  # já tinha entrado no pedaço anterior: não anima de novo
            cmd = re.sub(r"\\t\([^()]*\)|\\fsc[xy]\d+", "", cmd)
        linhas.append(f"Dialogue: 0,{_t(a - de)},{_t(b - de)},{estilo},,0,0,0,,{{{cmd}}}{texto}")
    base = "0,0,0,0,100,100,0,0"
    destino.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {LARG}
PlayResY: {ALT}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Legenda,{FONTE.stem},104,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,{base},1,9,4,5,0,0,0,1
Style: Gancho,{FONTE.stem},92,&H00101010,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,{base},3,16,0,5,0,0,0,1
Style: Jogo,{FONTE.stem},44,&H00FFFFFF,&H00FFFFFF,&H50000000,&H50000000,{base},3,12,0,5,0,0,0,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
""" + "\n".join(linhas) + "\n", encoding="utf-8")
    return destino
