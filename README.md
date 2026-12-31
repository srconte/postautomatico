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

## Buscar vídeos no YouTube

Em **🔎 Buscar vídeos** o sistema acha gravações longas de Roblox, baixa e corta. Vem desligado; ao ligar, o painel explica os
riscos. Só entram vídeos com licença **Creative Commons** ou de **canais que você cadastrou porque te autorizaram**. A licença é
conferida de novo na hora de baixar, e o crédito vai sozinho na descrição. O link do jogo é tirado da descrição do vídeo original
ou do nome no título.

**Só vídeo brasileiro:** o sistema olha o idioma informado, o país do canal e as palavras do título e da descrição. Na dúvida, o vídeo
fica de fora. Canal que você cadastrou à mão não passa por esse filtro.

A lista também mostra vídeos que estão estourando mas dependem de autorização, com uma mensagem pronta para mandar ao dono do canal.

### 🤖 Piloto automático

Ligado em *Faz tudo e posta sozinho*, ele trabalha de hora em hora:

1. Se faltam Shorts para os próximos 2 dias, procura pelos jogos que estão em alta no Roblox (ou pelo assunto que você escolher).
   Não achou? Vale qualquer jogo de Roblox: insiste a cada hora com outros jogos, assuntos e períodos (até 4 anos atrás), por até 60 buscas por dia. No dia
   seguinte, continua de onde parou.
2. Dá uma força a cada vídeo: views por dia, quanto passou do tamanho do canal, reação do público e jogo do momento.
3. A IA descarta compilação, repost e vídeo que não rende, e escolhe o melhor.
4. Baixa, corta (os 2 melhores momentos) e monta só os cortes com nota 65 ou mais.
5. A IA olha cada Short pronto. Aprovado, entra na agenda. Reprovado, fica em *Cortes* esperando você.

**Variedade:** no máximo 2 por dia da mesma pessoa, tanto nos vídeos baixados quanto nos Shorts agendados. Entre os bons, vai primeiro
quem apareceu menos na semana. Vídeo que você mesmo envia não entra no limite.

Limites: 3 vídeos por dia, até 45 minutos cada. Ele para sozinho se o YouTube bloquear o download (e não houver ajudante) ou travar os Shorts em privado.
No modo *Acha e corta, eu aprovo*, nada sai antes de você assistir.

- Baixar vídeos por programas sem autorização do YouTube vai contra as regras dele e pode atrapalhar a auditoria do app do Google.
- O YouTube costuma bloquear downloads feitos de servidores. Para isso existe o ajudante, logo abaixo.

### 💻 Ajudante no seu computador

Quando o YouTube barra a VPS, um domínio não resolve: o endereço (IP) de quem baixa continua o mesmo. O ajudante é um programa pequeno
que roda no seu Mac ou Windows, baixa pela sua internet os vídeos que o painel pediu e entrega na VPS. O resto segue automático.

- **Instalar:** copie o comando que aparece em *Buscar vídeos* e cole no Terminal (Mac) ou no PowerShell (Windows).
- **Acompanhar:** a barra no alto do painel mostra a porcentagem, ou avisa se o computador está desconectado.
- **Funciona** enquanto o computador estiver ligado e com internet. Se desligar, os pedidos esperam.
- **Segurança:** ele tem uma chave própria, que não abre o painel. Só aceita da VPS o código de um vídeo do YouTube, só conversa com
  o painel (e com o YouTube, pelo yt-dlp) e só mexe na própria pasta. Não usa sua conta nem seus cookies.
- **Onde fica:** `~/.cortes-roblox` no Mac e `%LOCALAPPDATA%\CortesRoblox` no Windows. O painel mostra como remover.

## 🎵 TikTok

Cada Short publicado no YouTube vai também para a sua conta do TikTok, como **rascunho**: chega um aviso na Caixa de entrada do
aplicativo, você cola a legenda (o painel mostra pronta para copiar) e publica.

- **Conectar:** o passo a passo está em *🎵 TikTok*, no painel. Não precisa de domínio nem de HTTPS. O app fica no modo Sandbox.
- **Por que não posta direto:** app sem auditoria só pode postar direto em conta privada, e as
  [regras do TikTok](https://developers.tiktok.com/docs/en/content-sharing-guidelines) não aceitam ferramenta feita só para as contas de quem a usa.
- **Limite:** o TikTok guarda no máximo 5 rascunhos sem publicar em 24 horas. Os outros esperam na fila e vão depois.
- **Independente:** se o YouTube falhar, o TikTok recebe assim mesmo, e vice-versa. Nada é enviado duas vezes.

## Como os cortes são escolhidos

1. **Som**: mede onde o volume dispara (gritos, sustos, risadas).
2. **Fala**: a OpenAI transcreve com o tempo de cada palavra. Se ela falhar, o Gemini assume com legenda por frase.
3. **Escolha**: o Claude (ou o Gemini) lê a fala, olha quadros dos momentos candidatos e dá uma nota para cada um, levando em
   conta o que está em alta e o que já deu certo no seu canal.
   Saem no máximo **2 cortes por vídeo**, os mais fortes de até 8 momentos comparados.
4. **Montagem**: 1080x1920, sem as partes paradas, com legenda, frase de abertura e a edição escolhida (abaixo). Se houver câmera
   do jogador, ela vai em cima e o jogo embaixo.

Sem nenhuma chave de IA, ele ainda corta pelos picos de som, mas sem legenda e com textos simples.

### 🎙️ Edição e narrador

Em Configurações → *Edição dos cortes*:

- **Narrador comentando** (padrão): uma voz do canal comenta a jogada em 2 ou 3 falas escritas para aquele trecho. O som do jogo
  abaixa enquanto ela fala, a legenda muda de cor e, antes do ponto alto, a imagem pode congelar. Inclui tudo do item seguinte.
- **Só zoom, efeitos sonoros e abertura com o melhor momento**.
- **Corte limpo**.

A voz é do Gemini (`gemini-3.8-flash-tts`, com o `lite` de reserva) e usa a mesma chave. O plano grátis tem limite por dia. Sem voz, os
comentários saem escritos na tela, e *Montar de novo* tenta gravar outra vez. Na página de cada corte dá para mudar as falas, pedir
outra narração ou colocar narrador em um corte antigo.

O YouTube não monetiza vídeo de outra pessoa sem comentário ou mudança de verdade. O narrador ajuda nisso, mas não garante: narração
com cara de fórmula também é recusada. Por isso a IA recebe as últimas aberturas do canal e precisa começar diferente.

## O que o YouTube não deixa

- **Link em Shorts não é clicável** (nem na descrição, nem nos comentários), desde agosto de 2023. O link vai na descrição mesmo
  assim e o nome do jogo aparece na tela. [Fonte](https://support.google.com/youtube/answer/13748639?hl=en)
- **Vídeo de outra pessoa** com poucas mudanças não monetiza, nem com autorização, e pode render strike. Use gravação sua.
  [Fonte](https://support.google.com/youtube/answer/1311392?hl=en)
- **App do Google sem auditoria**: os vídeos enviados ficam travados em privado até o Google aprovar o projeto (é grátis).
  O painel avisa quando isso acontece. [Fonte](https://developers.google.com/youtube/v3/docs/videos/insert)
- **App do Google em modo Teste**: o login vence em 7 dias. Publique o app na Tela de consentimento OAuth.

## Espaço em disco

De hora em hora, o sistema apaga da VPS:

- o **corte publicado**, assim que o YouTube confirma que ele está no ar;
- o **vídeo grande**, quando todos os cortes dele já estão no ar ou foram apagados por você;
- o que passar de **3 dias** depois de publicado ou pronto, de qualquer jeito.

Se o YouTube travar um Short em privado, o arquivo fica os 3 dias para você poder baixar e postar à mão. Histórico, capa, números e
link continuam. Corte esperando a sua aprovação não é apagado sozinho, a não ser que tenha vindo do automático e
passe de 7 dias. O envio é recusado se for deixar menos de 3 GB livres.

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
| `cortes/editor.py`, `legendas.py`, `narrador.py` | montagem do Short, legenda e voz |
| `cortes/publicador.py`, `youtube.py`, `tiktok.py` | agenda e envio |
| `cortes/busca.py` | busca e download de vídeos liberados |
| `ajudante/`, `cortes/ajudante.py` | programa do computador de casa e a conversa dele com o painel |
| `cortes/radar.py`, `desempenho.py` | tendências e resultados |

O sistema antigo (posts da E10) está no histórico do git, no commit `27aeced`.
