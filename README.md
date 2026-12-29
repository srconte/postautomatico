# Cortes Roblox

Você envia uma gravação longa de Roblox e o sistema devolve **Shorts prontos para o YouTube**: escolhe os melhores
momentos, corta em pé, põe legenda e escreve título, descrição, hashtags e link do jogo. Você aprova e ele publica
nos horários do canal.

## Instalar ou atualizar na VPS

Primeira vez:

```bash
git clone https://github.com/srconte/postautomatico /opt/e10post && cd /opt/e10post && cp .env.example .env && nano .env
```

Sempre que quiser atualizar:

```bash
cd /opt/e10post && git pull && docker compose up -d --build
```

O painel abre em `http://IP_DA_VPS:8010`. O projeto do Docker ainda se chama `e10post` de propósito: assim ele substitui o
sistema antigo em vez de rodar ao lado dele. As portas 80 e 443 não são usadas e há limite de CPU e memória.

## Primeiros passos no painel

1. **⚙️ Configurações**: cole as chaves do Claude, da OpenAI e do Gemini e clique em testar.
2. **📺 Canal do YouTube**: conecte o canal de Roblox e responda se os vídeos são feitos para crianças. Nada é publicado antes
   disso, mesmo que já exista um canal conectado do sistema antigo.
3. **✂️ Enviar vídeo**: escolha a gravação, cole o link do jogo e envie. Se a internet cair, continua de onde parou.
4. **🎬 Cortes**: assista, edite se quiser e aprove. Cada corte aprovado entra na próxima vaga livre.
5. Quando estiver satisfeito, desligue o **modo teste** em Configurações.

## Como os cortes são escolhidos

1. **Som**: mede onde o volume dispara (gritos, sustos, risadas).
2. **Fala**: a OpenAI transcreve com o tempo de cada palavra. Se ela falhar, o Gemini assume com legenda por frase.
3. **Escolha**: o Claude (ou o Gemini) lê a fala, olha quadros dos momentos candidatos e dá uma nota para cada um, levando em
   conta o que está em alta e o que já deu certo no seu canal.
4. **Montagem**: corte limpo em 1080x1920, sem as partes paradas, com legenda e frase de abertura. Se houver câmera do
   jogador, ela vai em cima e o jogo embaixo.

Sem nenhuma chave de IA, ele ainda corta pelos picos de som, mas sem legenda e com textos simples.
Zoom, efeitos sonoros e abertura com o melhor momento são opcionais, em Configurações → *Edição extra*.

## O que o YouTube não deixa

- **Link em Shorts não é clicável** (nem na descrição, nem nos comentários), desde agosto de 2023. O link vai na descrição mesmo
  assim e o nome do jogo aparece na tela. [Fonte](https://support.google.com/youtube/answer/13748639?hl=en)
- **Vídeo de outra pessoa** com poucas mudanças não monetiza, nem com autorização, e pode render strike. Use gravação sua.
  [Fonte](https://support.google.com/youtube/answer/1311392?hl=en)
- **App do Google sem auditoria**: os vídeos enviados ficam travados em privado até o Google aprovar o projeto (é grátis).
  O painel avisa quando isso acontece. [Fonte](https://developers.google.com/youtube/v3/docs/videos/insert)
- **App do Google em modo Teste**: o login vence em 7 dias. Publique o app na Tela de consentimento OAuth.

## Espaço em disco

Todo dia, às 4h10, saem da VPS os cortes publicados e os vídeos grandes prontos há mais de 3 dias. Histórico, capa, números e
link continuam. O que ainda não foi aprovado nunca é apagado sozinho. O envio é recusado se for deixar menos de 3 GB livres.

## Atenção: 26/02/2027

A OpenAI vai desligar nessa data o `whisper-1`, o modelo que dá o tempo de cada palavra
([aviso](https://developers.openai.com/api/docs/deprecations)). O Gemini assume sozinho, com legenda por frase, desde que a chave
dele esteja salva.

## Para quem mexe no código

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python -m pytest -q
```

| Arquivo | O que faz |
|---|---|
| `cortes/web.py` | painel |
| `cortes/oficina.py` | fila de trabalho (uma tarefa por vez) e limpeza |
| `cortes/sinais.py`, `transcricao.py`, `seletor.py` | som, fala e escolha dos cortes |
| `cortes/editor.py`, `legendas.py` | montagem do Short |
| `cortes/publicador.py`, `youtube.py` | agenda e envio |
| `cortes/radar.py`, `desempenho.py` | tendências e resultados |

O sistema antigo (posts da E10) está no histórico do git, no commit `27aeced`.
