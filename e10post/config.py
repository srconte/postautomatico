"""Configuração dinâmica.

- Padrões de fábrica: config/marca.yaml e config/agenda.yaml (no repositório)
- O que você altera pelo painel fica em data/config/ (não se perde em atualizações)
- Ajustes técnicos (chaves, modo teste...) ficam em data/config/ajustes.json
  e têm prioridade sobre o .env
Tudo é relido automaticamente quando o arquivo muda: não precisa reiniciar.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, fields
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

DIR_DADOS = Path(os.getenv("DIR_DADOS", str(RAIZ / "data")))
DIR_CONFIG_USUARIO = DIR_DADOS / "config"
DIR_ASSETS_USUARIO = DIR_DADOS / "assets"   # logo e músicas enviados pelo painel


def _bool(v, padrao: bool) -> bool:
    if v is None or v == "":
        return padrao
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "sim", "yes", "on")


# ----------------------------------------------------------------------
# Ajustes técnicos
# ----------------------------------------------------------------------
# campo -> (variável do .env, padrão)
CAMPOS_AJUSTES = {
    "anthropic_api_key": ("ANTHROPIC_API_KEY", ""),
    "anthropic_model": ("ANTHROPIC_MODEL", "claude-opus-5-5"),
    "modo_ia": ("MODO_IA", "economico"),
    "openai_api_key": ("OPENAI_API_KEY", ""),
    "gemini_api_key": ("GEMINI_API_KEY", ""),
    "gemini_modelo": ("GEMINI_MODELO", "gemini-3.5-flash-lite"),
    "ia_texto": ("IA_TEXTO", "gemini"),
    "ia_pesquisa": ("IA_PESQUISA", "gemini"),
    "fonte_imagens": ("FONTE_IMAGENS", "ia"),
    "imagens_ia_modo": ("IMAGENS_IA_MODO", "arte"),
    "imagens_ia_modelo": ("IMAGENS_IA_MODELO", "gpt-image-1"),
    "imagens_ia_qualidade": ("IMAGENS_IA_QUALIDADE", "medium"),
    "imagens_ia_limite_dia": ("IMAGENS_IA_LIMITE_DIA", "8"),
    "fuso_horario": ("FUSO_HORARIO", "America/Sao_Paulo"),
    "url_publica": ("URL_PUBLICA", "http://localhost:8000"),
    "aprovacao_manual": ("APROVACAO_MANUAL", True),
    "modo_teste": ("MODO_TESTE", True),
    "ig_user_id": ("IG_USER_ID", ""),
    "ig_token": ("IG_ACCESS_TOKEN", ""),
    "ig_api_base": ("IG_API_BASE", "https://graph.facebook.com/v23.0"),
    # YouTube (OAuth do Google)
    "youtube_client_id": ("YOUTUBE_CLIENT_ID", ""),
    "youtube_client_secret": ("YOUTUBE_CLIENT_SECRET", ""),
    "youtube_refresh_token": ("YOUTUBE_REFRESH_TOKEN", ""),
    "youtube_canal": ("YOUTUBE_CANAL", ""),
    "youtube_privacidade": ("YOUTUBE_PRIVACIDADE", "public"),
    # TikTok (Content Posting API)
    "tiktok_client_key": ("TIKTOK_CLIENT_KEY", ""),
    "tiktok_client_secret": ("TIKTOK_CLIENT_SECRET", ""),
    "tiktok_refresh_token": ("TIKTOK_REFRESH_TOKEN", ""),
    "tiktok_usuario": ("TIKTOK_USUARIO", ""),
    "pexels_api_key": ("PEXELS_API_KEY", ""),
    "pixabay_api_key": ("PIXABAY_API_KEY", ""),
    "ig_username": ("IG_USERNAME", ""),
    "meta_app_id": ("META_APP_ID", ""),
    "voz_provedor": ("VOZ_PROVEDOR", "edge"),
    "voz_nome": ("VOZ_NOME", "pt-BR-AntonioNeural"),
    "voz_velocidade": ("VOZ_VELOCIDADE", "+8%"),
    "elevenlabs_api_key": ("ELEVENLABS_API_KEY", ""),
    "elevenlabs_voz_id": ("ELEVENLABS_VOZ_ID", ""),
    "volume_musica": ("VOLUME_MUSICA", 0.35),
    "meta_app_secret": ("META_APP_SECRET", ""),
    "ig_token_renovado_em": ("IG_TOKEN_RENOVADO_EM", ""),
}
SEGREDOS = {"anthropic_api_key", "openai_api_key", "gemini_api_key", "ig_token", "meta_app_secret", "elevenlabs_api_key", "pexels_api_key", "pixabay_api_key",
            "youtube_client_secret", "youtube_refresh_token", "tiktok_client_secret", "tiktok_refresh_token"}


@dataclass
class Settings:
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"
    fuso_horario: str = "America/Sao_Paulo"
    url_publica: str = ""
    aprovacao_manual: bool = True
    modo_teste: bool = True
    ig_user_id: str = ""
    ig_token: str = ""
    ig_api_base: str = ""
    youtube_client_id: str = ""
    youtube_client_secret: str = ""
    youtube_refresh_token: str = ""
    youtube_canal: str = ""
    youtube_privacidade: str = "public"
    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    tiktok_refresh_token: str = ""
    tiktok_usuario: str = ""
    pexels_api_key: str = ""
    pixabay_api_key: str = ""
    ig_username: str = ""
    meta_app_id: str = ""
    modo_ia: str = "economico"
    openai_api_key: str = ""
    gemini_api_key: str = ""
    gemini_modelo: str = "gemini-3.5-flash-lite"
    ia_texto: str = "gemini"
    ia_pesquisa: str = "gemini"
    fonte_imagens: str = "ia"
    imagens_ia_modo: str = "arte"  # "arte": GPT faz a arte inteira (com o título); "fundo": só a imagem de fundo
    imagens_ia_modelo: str = "gpt-image-1"
    imagens_ia_qualidade: str = "medium"
    imagens_ia_limite_dia: str = "8"
    voz_provedor: str = "edge"
    voz_nome: str = "pt-BR-AntonioNeural"
    voz_velocidade: str = "+8%"
    elevenlabs_api_key: str = ""
    elevenlabs_voz_id: str = ""
    volume_musica: float = 0.35
    meta_app_secret: str = ""
    ig_token_renovado_em: str = ""
    painel_usuario: str = os.getenv("PAINEL_USUARIO", "admin")
    painel_senha: str = os.getenv("PAINEL_SENHA", "")

    @property
    def tem_claude(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def tem_ia(self) -> bool:
        """Alguma IA de texto ligada (Claude ou Gemini)."""
        return bool(self.anthropic_api_key or self.gemini_api_key)

    @property
    def fuso(self) -> ZoneInfo:
        return ZoneInfo(self.fuso_horario)

    @property
    def dir_dados(self) -> Path:
        return DIR_DADOS

    @property
    def dir_midia(self) -> Path:
        return DIR_DADOS / "midia"

    @property
    def db_path(self) -> Path:
        return DIR_DADOS / "e10post.db"


_ARQ_AJUSTES = DIR_CONFIG_USUARIO / "ajustes.json"
_cache: dict[str, tuple[float, object]] = {}


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime_ns
    except FileNotFoundError:
        return -1


def ajustes_salvos() -> dict:
    if _ARQ_AJUSTES.exists():
        return json.loads(_ARQ_AJUSTES.read_text(encoding="utf-8"))
    return {}


def settings() -> Settings:
    chave = _mtime(_ARQ_AJUSTES)
    em_cache = _cache.get("settings")
    if em_cache and em_cache[0] == chave:
        return em_cache[1]  # type: ignore[return-value]
    salvos = ajustes_salvos()
    valores = {}
    for campo, (env, padrao) in CAMPOS_AJUSTES.items():
        v = salvos.get(campo)
        if v is None or v == "":
            v = os.getenv(env, padrao)
        valores[campo] = _bool(v, padrao) if isinstance(padrao, bool) else str(v)
    valores["url_publica"] = valores["url_publica"].rstrip("/")
    s = Settings(**valores)
    for d in (s.dir_midia, DIR_DADOS / "repost_autorizado", DIR_CONFIG_USUARIO, DIR_ASSETS_USUARIO / "musicas"):
        d.mkdir(parents=True, exist_ok=True)
    _cache["settings"] = (chave, s)
    return s


def apagar_ajustes(*campos: str) -> None:
    """Remove campos salvos (ex.: desconectar uma conta)."""
    atuais = ajustes_salvos()
    for c in campos:
        atuais[c] = ""
    DIR_CONFIG_USUARIO.mkdir(parents=True, exist_ok=True)
    _ARQ_AJUSTES.write_text(json.dumps(atuais, ensure_ascii=False, indent=2), encoding="utf-8")


def salvar_ajustes(novos: dict) -> None:
    atuais = ajustes_salvos()
    for k, v in novos.items():
        if k not in CAMPOS_AJUSTES:
            continue
        if k in SEGREDOS and not v:
            continue  # campo de segredo vazio = manter o atual
        atuais[k] = v
    from datetime import datetime
    atuais["_salvo_em"] = datetime.now(ZoneInfo(atuais.get("fuso_horario") or "America/Sao_Paulo")).isoformat()
    DIR_CONFIG_USUARIO.mkdir(parents=True, exist_ok=True)
    _ARQ_AJUSTES.write_text(json.dumps(atuais, ensure_ascii=False, indent=2), encoding="utf-8")


# ----------------------------------------------------------------------
# Marca e agenda (YAML)
# ----------------------------------------------------------------------
def _arquivo(nome: str) -> Path:
    usuario = DIR_CONFIG_USUARIO / nome
    return usuario if usuario.exists() else RAIZ / "config" / nome


def _ler_yaml(nome: str) -> dict:
    p = _arquivo(nome)
    chave = (str(p), _mtime(p))
    em_cache = _cache.get(nome)
    if em_cache and em_cache[0] == chave:
        return em_cache[1]  # type: ignore[return-value]
    with open(p, encoding="utf-8") as f:
        dados = yaml.safe_load(f) or {}
    _cache[nome] = (chave, dados)  # type: ignore[assignment]
    return dados


def _salvar_yaml(nome: str, dados: dict) -> None:
    DIR_CONFIG_USUARIO.mkdir(parents=True, exist_ok=True)
    with open(DIR_CONFIG_USUARIO / nome, "w", encoding="utf-8") as f:
        yaml.safe_dump(dados, f, allow_unicode=True, sort_keys=False, width=1000)


def marca() -> dict:
    return _ler_yaml("marca.yaml")


def agenda() -> dict:
    return _ler_yaml("agenda.yaml")


def salvar_marca(dados: dict) -> None:
    _salvar_yaml("marca.yaml", dados)


def salvar_agenda(dados: dict) -> None:
    _salvar_yaml("agenda.yaml", dados)


# Agenda recomendada (pesquisa de 2026, público B2B: vendedores e gestores de provedores no Brasil).
# Feed no horário comercial/almoço de seg a qui; Reels no fim da tarde (qua/qui são os dias mais fortes
# no Instagram; sexta 16h-19h é o melhor horário de Shorts); stories todo dia útil; fim de semana leve.
UTEIS = ["seg", "ter", "qua", "qui", "sex"]
AGENDA_RECOMENDADA = {
    "instagram": {
        "feed": [{"horario": "12:00", "dias": ["seg", "ter", "qua", "qui"],
                  "pilares_rotativos": ["dica_vendas_carrossel", "vantagens_e10", "dica_vendas_carrossel",
                                        "telecom_curiosidade", "o_que_a_e10_faz", "frase_vendas"]}],
        "reels": [{"horario": "18:30", "dias": ["ter", "qua", "qui", "sex"],
                   "pilares_rotativos": ["dica_vendas_video", "tendencia_telecom", "vantagens_e10_video"]}],
        "stories": [{"horario": "08:30", "dias": UTEIS, "pilar": "frase_vendas"},
                    {"horario": "12:30", "dias": UTEIS, "pilar": "dica_rapida"},
                    {"horario": "19:30", "dias": UTEIS, "pilar": "chamada_acao"},
                    {"horario": "10:30", "dias": ["sab"], "pilar": "dica_rapida"}],
    },
    "motion": {"ativo": True, "horario": "18:30", "dias": ["ter", "sex"]},
    "youtube": {"horario": "19:00"},
    "tiktok": {"horario": "19:30"},
}


# Vídeos animados (motion graphics): roteiro mais caprichado, 2x por semana por padrão
PILARES_MOTION = {
    "motion_estatistica": {"nome": "Motion: estatística de vendas", "motion": True, "carrossel": False,
                           "descricao": "Vídeo animado com 1 a 3 números/estatísticas sobre vendas, atendimento ou "
                           "telecom (contador animado), o que eles significam e o que o vendedor deve fazer. "
                           "Use só dados conhecidos e cite a fonte; se não tiver certeza, use exemplo ilustrativo "
                           "e diga que é exemplo."},
    "motion_storytelling": {"nome": "Motion: história (storytelling)", "motion": True, "carrossel": False,
                            "descricao": "Vídeo animado contando uma história curta de vendas (vendedor, cliente, "
                            "virada, lição), com começo, conflito e final. Personagens fictícios, deixe claro que é "
                            "ilustração."},
    "motion_objecao": {"nome": "Motion: quebra de objeção", "motion": True, "carrossel": False,
                       "descricao": "Vídeo animado com objeções comuns de clientes de internet/telecom ('tá caro', "
                       "'vou pensar', 'já tenho operadora') e a resposta certa do vendedor, em forma de conversa."},
    "motion_spin": {"nome": "Motion: SPIN Selling", "motion": True, "carrossel": False,
                    "descricao": "Vídeo animado ensinando o SPIN Selling (Situação, Problema, Implicação, "
                    "Necessidade) com perguntas de exemplo para venda de internet/telecom."},
    "motion_rapport": {"nome": "Motion: rapport e conexão", "motion": True, "carrossel": False,
                       "descricao": "Vídeo animado sobre rapport: como criar conexão e confiança com o cliente em "
                       "poucos segundos (no balcão, telefone e WhatsApp), com exemplos certo x errado."},
    "motion_pitch": {"nome": "Motion: pitch de vendas", "motion": True, "carrossel": False,
                     "descricao": "Vídeo animado mostrando como montar um pitch curto e forte (benefício em vez de "
                     "característica), com antes x depois de uma fala real de vendedor."},
    "motion_dicas": {"nome": "Motion: dicas e soluções de vendas", "motion": True, "carrossel": False,
                     "descricao": "Vídeo animado com 3 a 5 dicas práticas ou soluções para um problema comum do "
                     "time de vendas (follow-up, fechamento, metas, pós-venda)."},
    "motion_cliente_bravo": {"nome": "Motion: cliente bravo e objeções (animação 2D)", "motion": True,
                             "carrossel": False,
                             "descricao": "Animação 2D com personagens (cena 'personagens'): cliente irritado (internet "
                             "caiu, cobrança errada, técnico não veio, quer cancelar) ou uma objeção difícil ('tá caro', "
                             "'vou pensar', 'o concorrente é mais barato'). Mostre o jeito errado e o jeito certo de "
                             "responder (escuta, empatia, solução, combinar o próximo passo) e a frase exata que o "
                             "vendedor/atendente pode usar."},
    "motion_tecnico": {"nome": "Motion: técnico para vender (iniciante)", "motion": True, "carrossel": False,
                       "descricao": "Vídeo animado que ensina ao vendedor INICIANTE de provedor a parte técnica que ele "
                       "precisa para vender, de um jeito simples, com a cena 'fluxo' mostrando o caminho: como a "
                       "internet chega na casa (provedor, fibra óptica, caixa na rua, ONU, roteador, aparelhos), "
                       "Wi-Fi 2.4 GHz x 5 GHz, onde colocar o roteador, mega contratado x velocidade real no celular, "
                       "cabo x Wi-Fi, ping/latência para jogos e chamadas, Wi-Fi 6 e mesh, quantos aparelhos o plano "
                       "aguenta, fibra x rádio x cabo. Sempre termine com COMO USAR ISSO NA VENDA (a frase que o "
                       "vendedor fala para o cliente). Um assunto por vídeo, sem jargão sem explicar."},
}
MOTION_PADRAO = {"ativo": True, "horario": "18:30", "dias": ["ter", "sex"],
                 "todos_reels": True,  # TODO Reel/Short vira vídeo animado, com roteiro viral do Claude
                 "legendas": True,     # legenda dinâmica palavra por palavra
                 "efeitos": True,      # efeitos sonoros no tempo das animações
                 "ilustracoes": 4,     # cenas por vídeo desenhadas pelo GPT (0 = nenhuma)
                 "pilares_rotativos": ["motion_cliente_bravo", "motion_tecnico", "motion_spin", "motion_objecao",
                                       "motion_cliente_bravo", "motion_tecnico", "motion_estatistica",
                                       "motion_storytelling", "motion_rapport", "motion_pitch", "motion_dicas"]}


def pilares() -> dict[str, dict]:
    """Tipos de conteúdo (editáveis no painel). chave -> {nome, descricao, carrossel}"""
    return {**PILARES_MOTION, **agenda().get("pilares", {})}


def config_motion() -> dict:
    return {**MOTION_PADRAO, **(agenda().get("motion") or {})}


def e_motion(pilar: str) -> bool:
    return bool(pilares().get(pilar, {}).get("motion"))


SEM_ANIMACAO = ("meu_video", "repost_autorizado")  # vídeos que já vêm prontos


def reel_animado(pilar: str, formato: str) -> bool:
    """Este vídeo é feito em motion graphics? (os de motion sempre; os demais Reels se 'todos_reels' estiver ligado)"""
    if formato != "reel" or pilar in SEM_ANIMACAO:
        return False
    return e_motion(pilar) or bool(config_motion().get("todos_reels", True))


def caminho(rel: str) -> Path:
    """Resolve caminhos de assets: primeiro o que foi enviado pelo painel, depois o repositório."""
    p = Path(rel)
    if p.is_absolute():
        return p
    enviado = DIR_DADOS / rel
    return enviado if enviado.exists() else RAIZ / p


def pastas_musicas() -> list[Path]:
    """Primeiro as músicas enviadas por você; por último as trilhas originais criadas pelo Compositor."""
    return [DIR_ASSETS_USUARIO / "musicas", RAIZ / "assets" / "musicas", settings().dir_dados / "musicas_geradas"]
