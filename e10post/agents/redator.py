"""Agente Redator: escreve o texto das artes, a legenda e os roteiros."""
from __future__ import annotations

import random

from pydantic import BaseModel, Field

from ..config import e_motion, marca, reel_animado, settings
from ..llm import gerar_estruturado
from .base import contexto_marca, descricao_pilar
from .estrategista import Pauta


class Slide(BaseModel):
    titulo: str = Field(description="Texto grande da arte (curto e forte)")
    texto: str = Field(default="", description="Texto de apoio menor (pode ser vazio)")
    busca_imagem: str = Field(default="", description="2 a 4 palavras EM INGLÊS para achar foto/vídeo de banco "
                              "que combine com esta cena, seguindo a direção de imagem da marca")
    cena_imagem: str = Field(default="", description="SÓ NO 1º SLIDE de feed/story/carrossel, OU nas cenas ilustradas "
                             "do vídeo animado (gancho, historia, frase, cta): descrição EM INGLÊS "
                             "da imagem ideal para ilustrar o post (sujeito, ação, cenário, emoção; 1 a 2 frases). "
                             "Criativa e chamativa, nada genérico. Sem texto dentro da imagem.")
    fala: str = Field(default="", description="SÓ PARA REEL: o que o locutor fala nesta cena, em português natural "
                      "de conversa (1 ou 2 frases, até 22 palavras). Complementa o texto da tela, não repete igual. "
                      "Sem emojis, sem hashtags. Escreva 'É dez' em vez de 'E10'.")
    # --- só para vídeos animados (motion) ---
    tipo_cena: str = Field(default="", description="SÓ PARA MOTION: gancho | numero | lista | etapas | objecao | "
                           "comparacao | historia | frase | cta | chat | ligacao | quiz | grafico | fluxo | personagens | casa")
    numero: str = Field(default="", description="SÓ cena 'numero': o número como aparece na tela (ex.: '73%', "
                        "'R$ 1.200', '3x', '5 segundos')")
    itens: list[str] = Field(default_factory=list, description="SÓ cenas lista/etapas/comparacao/chat/quiz/grafico. "
                             "lista: 3 a 4 itens curtos (até 8 palavras). etapas: 'LETRA OU Nº: descrição curta' (ex.: "
                             "'S: Situação do cliente'). comparacao: exatamente 2 itens [jeito errado, jeito certo] (até "
                             "16 palavras). chat: 3 a 5 mensagens 'C: ...' (cliente) e 'V: ...' (vendedor), até 14 "
                             "palavras cada. quiz: 3 alternativas 'A) ...', 'B) ...', 'C) ...' (até 9 palavras). "
                             "grafico: 2 a 4 barras 'Rótulo: número' (ex.: 'Sem retorno: 8%'). fluxo: 3 a 5 etapas "
                             "de um caminho 'Nome: explicação curta' (ex.: 'ONU: aparelho que recebe a fibra'). "
                             "personagens: 2 a 4 falas 'C(emoção): ...' (cliente) e 'V(emoção): ...' (vendedor), até 14 "
                             "palavras; emoção entre bravo, neutro, feliz, pensativo, triste, surpreso")
    imagem_modo: str = Field(default="", description="SÓ PARA MOTION, em cena com cena_imagem: 'fundo' (a ilustração "
                             "ocupa a tela toda, com câmera em movimento) ou 'recorte' (só o personagem/objeto, recortado, "
                             "pulando na tela abaixo do texto; vale em gancho e frase)")
    rotulo: str = Field(default="", description="Etiqueta pequena opcional. historia: ex. 'Capítulo 1', "
                        "'A virada'. comparacao: 'Errado|Certo', 'Antes|Depois' ou 'Mito|Verdade'. casa: caminho, ruim, bom "
                        "ou frequencias. chat e ligacao: "
                        "nome do cliente (ex.: 'Dona Marta'). quiz: a letra da alternativa certa (A, B ou C). "
                        "objecao: vazio")
    fonte_dado: str = Field(default="", description="SÓ cena 'numero': de onde vem o dado (ou 'exemplo ilustrativo')")


class Conteudo(BaseModel):
    titulo: str = Field(description="Título interno do post, para histórico")
    ganchos: list[str] = Field(default_factory=list, description="SÓ PARA VÍDEO ANIMADO: 5 ganchos bem diferentes "
                               "(até 7 palavras) testados antes de escrever; o MELHOR vira a 1ª cena")
    estilo_visual: str = Field(default="", description="SÓ PARA VÍDEO ANIMADO, EM INGLÊS: o visual único que TODAS as "
                               "ilustrações do vídeo seguem (técnica, luz, cores) e a aparência fixa dos personagens que se "
                               "repetem (idade, cabelo, pele, roupa). 2 a 4 frases")
    slides: list[Slide]
    legenda: str = Field(description="Legenda do post SEM as hashtags")
    hashtags: list[str]
    clima_musica: str = Field(default="", description="SÓ PARA REEL: clima da trilha, uma palavra entre: "
                              "animada, motivacional, corporativa, calma, tensa, divertida")
    estrategia: str = Field(default="", description="SÓ PARA VÍDEO ANIMADO: em 1 ou 2 frases, o formato escolhido e "
                            "por que ele tem chance de viralizar (gancho, gatilho de retenção, motivo para comentar, "
                            "salvar ou compartilhar)")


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
    "motion": "VÍDEO ANIMADO (motion graphics 2D) para Reels e YouTube Shorts, feito para VIRALIZAR: de 6 a 9 cenas, "
              "25 a 45 segundos de fala no total, ritmo rápido. Cada slide é uma cena; varie 'tipo_cena' (nunca o "
              "mesmo tipo seguido):\n"
              "- gancho: SEMPRE a 1ª cena. titulo = frase de até 7 palavras que para o dedo em 1 segundo (curiosidade, "
              "polêmica, erro comum, promessa concreta, 'POV:'). texto = complemento curto ou vazio.\n"
              "- chat: conversa de WhatsApp cliente x vendedor (itens 'C: ...'/'V: ...'; rotulo = nome do cliente). "
              "Ótimo para mostrar a resposta certa a uma objeção ou um atendimento que vende.\n"
              "- ligacao: cliente ligando; rotulo = nome, titulo = a frase que o cliente fala (até 10 palavras).\n"
              "- quiz: pergunta no titulo + 3 alternativas em itens + rotulo = letra certa. Gera comentários; "
              "a fala desafia: 'responde aí antes de eu revelar'.\n"
              "- grafico: barras comparando números (itens 'Rótulo: número'); use só dado real com fonte, ou diga que "
              "é exemplo ilustrativo no texto.\n"
              "- personagens: ANIMAÇÃO 2D com cliente e vendedor desenhados conversando, com emoção que muda "
              "(ex.: 'C(bravo): É a terceira vez que cai!', 'V(neutro): Você tem razão, vou resolver agora', "
              "'C(feliz): Assim sim!'). Use para objeções, cliente bravo, retenção e atendimento; titulo curto opcional. "
              "Pode usar 2 cenas 'personagens' no vídeo (a errada e a certa), desde que não fiquem seguidas.\n"
              "- casa: CARTOON da casa em corte mostrando de verdade: poste, fibra com a luz correndo, ONU, "
              "roteador soltando Wi-Fi e aparelhos conectando (✓) ou sem sinal (✕). rotulo = 'caminho' (como a "
              "internet chega), 'ruim' (roteador escondido no armário: sinal não chega), 'bom' (roteador no alto e no "
              "meio da casa) ou 'frequencias' (2.4 GHz vai longe x 5 GHz mais rápido e mais perto). titulo curto. "
              "Ótimo para vídeos técnicos; use 'ruim' e depois 'bom' em cenas separadas.\n"
              "- fluxo: caminho/diagrama animado com o sinal correndo (itens 'Nome: explicação curta', 3 a 5). "
              "Perfeito para explicar a parte técnica: como a internet chega na casa, fibra -> ONU -> roteador.\n"
              "- numero: estatística animada ('numero', titulo, texto, fonte_dado). Nunca invente estatística como real.\n"
              "- lista: titulo + 3 a 4 itens curtos.\n"
              "- etapas: método passo a passo, itens 'LETRA: descrição' (SPIN, funil, roteiro de atendimento).\n"
              "- objecao: titulo 'Quando o cliente diz...', itens[0] = objeção, texto = resposta ideal (até 22 palavras).\n"
              "- comparacao: itens [errado, certo] + rotulo 'Errado|Certo', 'Antes|Depois' ou 'Mito|Verdade'.\n"
              "- historia: storytelling (titulo = o momento, texto = detalhe, rotulo = capítulo, busca_imagem em inglês).\n"
              "- frase: frase de impacto autoral (até 12 palavras).\n"
              "- cta: SEMPRE a última cena: titulo = convite, texto = chamada da marca.\n"
              "ILUSTRAÇÕES (feitas pelo GPT, dão cara de desenho animado de verdade): escolha de 3 a 4 cenas entre "
              "gancho, historia, frase e cta e preencha 'cena_imagem' e 'imagem_modo'. O gancho SEMPRE tem ilustração. "
              "Inclua pelo menos 1 cena 'historia' ilustrada no meio do vídeo. Cada ilustração mostra uma AÇÃO com emoção "
              "exagerada e um detalhe engraçado ou inesperado (ex.: cliente segurando o roteador como um bebê; vendedor "
              "soterrado por papéis de cancelamento), nunca gente posando ou aperto de mão. Repita os mesmos personagens. "
              "Em 'estilo_visual' defina UM visual marcante e varie de um vídeo para outro: 3D cartoon de cinema, massinha "
              "(claymation), história em quadrinhos, papel recortado, ilustração vetorial ousada, pixel art, anime. "
              "Não peça texto dentro da imagem nem imite personagem ou marca existente.\n"
              "REGRAS DE VIRALIZAÇÃO: o gancho entrega o motivo para ficar nos primeiros 2 segundos; abra um 'loop' "
              "('a terceira é a que mais vende', 'no fim eu te mostro a resposta') e feche só no fim; cada cena traz "
              "uma informação nova (sem enrolação); fale com o vendedor/gestor de provedor como um colega experiente; "
              "termine com algo para salvar ou comentar. O campo 'fala' é a locução de cada cena: 1 ou 2 frases, até 22 "
              "palavras, linguagem falada do Brasil, sem ler a tela palavra por palavra (a fala vira legenda dinâmica). "
              "Antes do roteiro, escreva 5 'ganchos' diferentes e use o mais forte. Preencha 'estrategia'.",
}


FORMATOS_VIRAIS = (
    "POV (ex.: 'POV: o cliente pediu desconto e você...')", "3 erros que fazem o vendedor de internet perder a venda",
    "conversa de WhatsApp: resposta errada x resposta que fecha", "quiz: o que você responderia?",
    "mito x verdade de vendas de provedor", "antes x depois do treinamento (com números de exemplo)",
    "simulação de ligação de cliente querendo cancelar (retenção)", "história real contada em 30 segundos",
    "o hack de 10 segundos que aumenta a conversão", "reagindo a uma objeção clássica ('tá caro', 'vou pensar')",
    "técnico simples para vendedor iniciante (como a internet chega na casa, roteador, Wi-Fi 5 GHz, mega x real)",
)


def _contexto_viral() -> str:
    """Tendências achadas pelo Caçador + posts campeões da conta + o que já foi feito (para não repetir)."""
    from .. import db
    partes = []
    try:
        tend = db.listar_tendencias(8)
    except Exception:  # noqa: BLE001
        tend = []
    if tend:
        partes.append("O QUE ESTÁ VIRALIZANDO AGORA (achado pelo Caçador):\n" + "\n".join(
            f"- {t.get('titulo', '')} [{t.get('plataforma', '')}] formato: {t.get('formato_viral', '') or '?'}; "
            f"por que viralizou: {(t.get('por_que_viralizou') or '')[:160]}; ideia: {(t.get('ideia_e10') or '')[:120]}"
            for t in tend))
    try:
        from .analista import campeoes
        top = campeoes(5)
    except Exception:  # noqa: BLE001
        top = []
    if top:
        partes.append("POSTS DA PRÓPRIA CONTA QUE MAIS DERAM CERTO (repita o que funcionou):\n" + "\n".join(
            f"- {(p.get('legenda') or '')[:140]} (pontos: {p.get('pontuacao', '?')})" for p in top))
    try:
        feitos = db.historico_titulos(25)
    except Exception:  # noqa: BLE001
        feitos = []
    if feitos:
        partes.append("JÁ FEITOS RECENTEMENTE (não repita tema nem gancho): " + " | ".join(feitos))
    partes.append("FORMATOS QUE COSTUMAM VIRALIZAR NO NICHO: " + "; ".join(FORMATOS_VIRAIS))
    return "\n\n".join(partes)


def escrever(p: Pauta) -> Conteudo:
    motion = reel_animado(p.pilar, p.formato)
    if not settings().tem_ia:
        return _demo_motion(p) if motion else _demo(p)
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
    if motion:
        sistema = sistema.replace("Você é o Redator (copywriter)", "Você é o Diretor de Vídeo e roteirista")
        pedido = (
            "Você DECIDE o melhor vídeo para viralizar hoje entre vendedores e gestores de provedores de internet: "
            "o tema, o formato e o roteiro. O tipo de conteúdo e o tema abaixo são só ponto de partida: se uma "
            "tendência ou um formato tiver mais chance de viralizar, use (sempre útil para quem vende internet/telecom "
            "e alinhado à E10).\n\n" + _contexto_viral() + "\n\n" + pedido)
    # vídeos (roteiro + locução + música) ficam com o Claude; textos de posts com o Gemini (se ligado)
    tarefa = "motion" if motion else ("video" if p.formato == "reel" else "texto")
    c = gerar_estruturado(sistema, pedido, Conteudo, tarefa=tarefa, esforco="high" if motion else "")
    if motion:
        c = ajustar_motion(c)
    return c


CENAS_ILUSTRADAS = ("gancho", "historia", "frase", "cta")  # onde o GPT pode desenhar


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
    for s in c.slides:
        if s.tipo_cena not in CENAS_ILUSTRADAS:
            s.cena_imagem = s.imagem_modo = ""  # chat, quiz, casa... já têm o próprio desenho
        elif s.cena_imagem:
            pode_recorte = s.tipo_cena in ("gancho", "frase")
            s.imagem_modo = "recorte" if pode_recorte and s.imagem_modo.strip().lower() == "recorte" else "fundo"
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
