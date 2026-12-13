"""Agente Redator: escreve o texto das artes, a legenda e os roteiros."""
from __future__ import annotations

import random

from pydantic import BaseModel, Field

from ..config import e_motion, marca, settings
from ..llm import gerar_estruturado
from .base import contexto_marca, descricao_pilar
from .estrategista import Pauta


class Slide(BaseModel):
    titulo: str = Field(description="Texto grande da arte (curto e forte)")
    texto: str = Field(default="", description="Texto de apoio menor (pode ser vazio)")
    busca_imagem: str = Field(default="", description="2 a 4 palavras EM INGLÊS para achar foto/vídeo de banco "
                              "que combine com esta cena, seguindo a direção de imagem da marca")
    cena_imagem: str = Field(default="", description="SÓ NO 1º SLIDE de feed/story/carrossel: descrição EM INGLÊS "
                             "da imagem ideal para ilustrar o post (sujeito, ação, cenário, emoção; 1 a 2 frases). "
                             "Criativa e chamativa, nada genérico. Sem texto dentro da imagem.")
    fala: str = Field(default="", description="SÓ PARA REEL: o que o locutor fala nesta cena, em português natural "
                      "de conversa (1 ou 2 frases, até 22 palavras). Complementa o texto da tela, não repete igual. "
                      "Sem emojis, sem hashtags. Escreva 'É dez' em vez de 'E10'.")
    # --- só para vídeos animados (motion) ---
    tipo_cena: str = Field(default="", description="SÓ PARA MOTION: gancho | numero | lista | etapas | objecao | "
                           "comparacao | historia | frase | cta")
    numero: str = Field(default="", description="SÓ cena 'numero': o número como aparece na tela (ex.: '73%', "
                        "'R$ 1.200', '3x', '5 segundos')")
    itens: list[str] = Field(default_factory=list, description="SÓ cenas lista/etapas/comparacao. lista: 3 a 5 itens "
                             "curtos (até 9 palavras). etapas: 'LETRA OU Nº: descrição curta' (ex.: 'S: Situação do "
                             "cliente'). comparacao: exatamente 2 itens [jeito errado, jeito certo] (até 18 palavras)")
    rotulo: str = Field(default="", description="Etiqueta pequena opcional. historia: ex. 'Capítulo 1', "
                        "'A virada'. comparacao: 'Errado|Certo' ou 'Antes|Depois'. objecao: vazio")
    fonte_dado: str = Field(default="", description="SÓ cena 'numero': de onde vem o dado (ou 'exemplo ilustrativo')")


class Conteudo(BaseModel):
    titulo: str = Field(description="Título interno do post, para histórico")
    slides: list[Slide]
    legenda: str = Field(description="Legenda do post SEM as hashtags")
    hashtags: list[str]
    clima_musica: str = Field(default="", description="SÓ PARA REEL: clima da trilha, uma palavra entre: "
                              "animada, motivacional, corporativa, calma, tensa, divertida")


REGRAS_FORMATO = {
    "feed": "1 slide. titulo com no máximo 10 palavras; texto com no máximo 25 palavras.",
    "carrossel": "Entre 5 e 7 slides. Slide 1 = capa com gancho forte (titulo até 8 palavras). "
                 "Slides do meio = um passo/ideia cada (titulo até 8 palavras, texto até 30 palavras). "
                 "Último slide = conclusão + chamada para seguir/salvar/falar com a E10.",
    "story": "1 slide. titulo com no máximo 12 palavras, texto até 15 palavras (pode ser vazio). "
             "Legenda curta (stories não mostram legenda, ela fica só como registro).",
    "reel": "Roteiro de 4 a 6 cenas com LOCUÇÃO; cada slide é o texto que aparece na tela "
            "(titulo até 8 palavras, texto até 14 palavras) e o campo 'fala' é a narração dessa cena "
            "(tom de especialista em vendas falando com o time, energia alta, frases curtas). "
            "Cena 1 = gancho que prende nos 2 primeiros segundos. Última cena = chamada para ação. "
            "O vídeo inteiro deve ter entre 20 e 40 segundos de fala.",
    "motion": "VÍDEO ANIMADO (motion graphics) de 7 a 10 cenas, 40 a 70 segundos de fala no total. É o conteúdo "
              "mais caprichado da semana: didático, com ritmo, e que dá vontade de assistir até o fim e salvar.\n"
              "Cada slide é uma cena; escolha 'tipo_cena' variando bastante (não repita o mesmo tipo seguido):\n"
              "- gancho: titulo = frase curta e provocativa (até 8 palavras), texto = complemento curto. SEMPRE a 1ª cena.\n"
              "- numero: estatística animada; preencha 'numero', titulo = o que o número significa (até 10 palavras), "
              "texto = implicação curta, fonte_dado. Nunca invente estatística como se fosse real.\n"
              "- lista: titulo + itens (3 a 5 dicas/perguntas curtas).\n"
              "- etapas: titulo do método + itens no formato 'LETRA: descrição' (ex.: SPIN, funil, passo a passo).\n"
              "- objecao: titulo = 'Quando o cliente diz...' ou similar; rotulo vazio; o campo 'texto' = resposta "
              "ideal do vendedor (até 25 palavras); coloque a OBJEÇÃO do cliente em 'itens'[0].\n"
              "- comparacao: titulo + itens [errado, certo] + rotulo 'Errado|Certo' ou 'Antes|Depois'.\n"
              "- historia: cena de storytelling; titulo = o momento da história (até 10 palavras), texto = detalhe, "
              "rotulo = capítulo; busca_imagem em inglês para a foto de fundo.\n"
              "- frase: frase de impacto autoral (até 14 palavras).\n"
              "- cta: SEMPRE a última cena; titulo = convite, texto = chamada da marca.\n"
              "O campo 'fala' de cada cena é a locução (1 a 3 frases, até 35 palavras), em tom de especialista "
              "conversando com o time: explica o que aparece na tela, sem ler a tela palavra por palavra. "
              "Storytelling: conte como história (personagem, conflito, virada, lição). Termine com a lição prática.",
}


def escrever(p: Pauta) -> Conteudo:
    motion = e_motion(p.pilar)
    if not settings().tem_ia:
        return _demo_motion(p) if motion and p.formato == "reel" else _demo(p)
    motion = motion and p.formato == "reel"
    m = marca()
    sistema = (
        "Você é o Redator (copywriter) da E10 Educacional, especialista em conteúdo para Instagram "
        "voltado a vendas e telecom. Escreve em português do Brasil, no tom de voz da marca.\n"
        "Regras fixas:\n"
        "- Sobre a E10, afirme SOMENTE o que está na ficha da marca. Nunca invente números, clientes ou depoimentos.\n"
        "- Respeite a lista 'proibido' da ficha.\n"
        "- Frases e dicas devem ser autorais (não copie frases famosas sem dar o crédito).\n"
        "- Legenda: gancho na 1ª linha, parágrafos curtos, termine com chamada para ação.\n"
        "- Hashtags: 8 a 15, misturando as da marca com específicas do assunto.\n"
        "- As 'diretrizes_do_dono' da ficha são ordens do dono da empresa: siga sempre.\n\n" + contexto_marca()
    )
    pedido = (
        f"Formato: {p.formato}\nTipo de conteúdo: {descricao_pilar(p.pilar)}\n"
        f"Tema: {p.tema or '(escolha você)'}\nÂngulo/gancho: {p.angulo or '(escolha você)'}\n"
        + (f"REFERÊNCIA QUE ESTÁ VIRALIZANDO: {p.inspiracao}\n"
           "Siga a ESTRUTURA que deu certo (tipo de gancho, ritmo, formato, estilo do texto na tela e das imagens), "
           "mas com conteúdo 100% autoral da E10. Nunca copie frases, roteiro ou imagens do original.\n"
           if p.inspiracao else
           (f"Referência viral (use só como inspiração, recrie com o olhar da E10): {p.referencia}\n" if p.referencia else ""))
        + f"Regras do formato: {REGRAS_FORMATO['motion' if motion else p.formato]}\n"
        + (f"Direção de imagem da marca (para o campo busca_imagem): {m.get('visual', {}).get('direcao_de_imagem', '')}\n"
           if m.get("visual", {}).get("usar_fotos") or m.get("visual", {}).get("usar_videos") else "")
        + f"Chamada padrão da marca: {m.get('chamada_padrao', '')}"
    )
    # vídeos (roteiro + locução + música) ficam com o Claude; textos de posts com o Gemini (se ligado)
    tarefa = "motion" if motion else ("video" if p.formato == "reel" else "texto")
    c = gerar_estruturado(sistema, pedido, Conteudo, tarefa=tarefa)
    if motion:
        c = ajustar_motion(c)
    return c


def ajustar_motion(c: Conteudo) -> Conteudo:
    """Garante gancho no começo e chamada no fim; tipos desconhecidos viram 'frase'."""
    from .animador import TIPOS
    for s in c.slides:
        if s.tipo_cena not in TIPOS:
            s.tipo_cena = "lista" if s.itens else ("numero" if s.numero else "frase")
    if c.slides and c.slides[0].tipo_cena != "gancho":
        c.slides[0].tipo_cena = "gancho"
    if c.slides and c.slides[-1].tipo_cena != "cta":
        c.slides.append(Slide(titulo="Quer seu time vendendo assim?", texto=marca().get("chamada_padrao", ""),
                              tipo_cena="cta", fala="Quer o seu time vendendo assim? Fala com a É dez. O link está na bio."))
    return c


def _demo_motion(p: Pauta) -> Conteudo:
    cta = marca().get("chamada_padrao", "Fale com a E10")
    slides = [
        Slide(tipo_cena="gancho", titulo="Seu vendedor fala demais e vende de menos", texto="Veja o método SPIN",
              fala="Se o seu vendedor fala mais do que o cliente, a venda está escapando. Vou te mostrar o porquê."),
        Slide(tipo_cena="etapas", titulo="Método SPIN Selling",
              itens=["S: Situação do cliente", "P: Problema que ele sente", "I: Implicação de não resolver",
                     "N: Necessidade da solução"],
              fala="O SPIN são quatro tipos de pergunta: situação, problema, implicação e necessidade."),
        Slide(tipo_cena="objecao", titulo="Quando o cliente diz...", itens=["Tá caro, vou pensar"],
              texto="Entendo! Caro comparado a quê? Quanto a internet caindo te custa hoje?",
              fala="E quando aparecer o tá caro, não brigue com o preço. Mostre o custo de ficar como está."),
        Slide(tipo_cena="comparacao", titulo="O pitch que vende", rotulo="Errado|Certo",
              itens=["Nosso plano tem 500 megas de fibra", "Você trabalha de casa sem travar nenhuma reunião"],
              fala="Pare de vender megas. Venda o que o cliente consegue fazer com eles."),
        Slide(tipo_cena="cta", titulo="Quer seu time vendendo assim?", texto=cta,
              fala="Quer o seu time vendendo assim? Fala com a É dez. O link está na bio."),
    ]
    return Conteudo(titulo="SPIN Selling na prática (motion)", slides=slides, clima_musica="corporativa",
                    legenda="Salve e mande para o seu time de vendas 👇", hashtags=list(marca().get("hashtags_base", [])))


# ----------------------------------------------------------------------
# Modo demonstração (sem chave da Anthropic): conteúdo pronto de exemplo
# ----------------------------------------------------------------------
_FRASES = [
    ("Cliente não compra internet.", "Compra o que ele consegue fazer com ela."),
    ("Quem pergunta mais, vende mais.", "Descubra a necessidade antes de falar de plano."),
    ("Objeção não é um não.", "É um pedido de mais informação."),
    ("Atendimento bom retém.", "Atendimento excelente gera indicação."),
    ("Meta batida começa no primeiro contato.", "Trate cada lead como o mais importante do dia."),
]
_DICAS = [
    ("Pare de vender megas", "Mostre o que o cliente vai conseguir fazer: home office, jogos, streaming sem travar."),
    ("Use o silêncio a seu favor", "Depois de apresentar o preço, espere o cliente falar primeiro."),
    ("Confirme a dor do cliente", "Repita com suas palavras o problema dele antes de oferecer a solução."),
]


def _demo(p: Pauta) -> Conteudo:
    m = marca()
    tags = list(m.get("hashtags_base", []))
    if p.formato == "carrossel":
        slides = [Slide(titulo="3 dicas para vender mais internet", texto="Arraste para o lado ➜")]
        slides += [Slide(titulo=t, texto=x) for t, x in _DICAS]
        slides.append(Slide(titulo="Quer sua equipe vendendo assim?", texto=m.get("chamada_padrao", "")))
        return Conteudo(titulo="3 dicas para vender mais internet", slides=slides,
                        legenda="Salve este post e compartilhe com seu time de vendas! 👇\n\n" + m.get("chamada_padrao", ""),
                        hashtags=tags)
    if p.formato == "reel":
        slides = [Slide(titulo="Você ainda vende megas?", texto="Então presta atenção 👀",
                        fala="Se o seu time ainda vende megas, você está deixando dinheiro na mesa. Presta atenção.")]
        slides += [Slide(titulo=t, texto=x, fala=f"{t}. {x}") for t, x in _DICAS]
        slides.append(Slide(titulo="Capacite seu time com a E10", texto=m.get("chamada_padrao", ""),
                            fala="Quer o seu time vendendo assim? Fala com a É dez. O link está na bio."))
        return Conteudo(titulo="Pare de vender megas (reel)", slides=slides,
                        legenda="Qual dessas você já usa? Comenta aqui! 👇", hashtags=tags, clima_musica="motivacional")
    if p.pilar in ("vantagens_e10", "o_que_a_e10_faz"):
        item = random.choice(m.get("vantagens" if p.pilar == "vantagens_e10" else "servicos", ["E10 Educacional"]))
        return Conteudo(titulo=item, slides=[Slide(titulo=item, texto=m.get("chamada_padrao", ""))],
                        legenda=f"{item}.\n\n{m.get('descricao', '').strip()}\n\n{m.get('chamada_padrao', '')}",
                        hashtags=tags)
    if p.pilar == "chamada_acao":
        return Conteudo(titulo="Chamada para ação", slides=[Slide(titulo="Sua equipe pronta para vender mais?",
                        texto="Fale com a E10 👉 link na bio")], legenda="", hashtags=[])
    t, x = random.choice(_FRASES if p.pilar == "frase_vendas" else _DICAS)
    return Conteudo(titulo=t, slides=[Slide(titulo=t, texto=x)], legenda=f"{t} {x}\n\n{m.get('chamada_padrao', '')}",
                    hashtags=tags)
