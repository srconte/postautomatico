# E10 Post Automático

Sistema que **cria e publica conteúdo todos os dias** para a E10 Educacional.
Fase 1: **Instagram** (feed, carrossel, stories e reels).
E também posta no **YouTube Shorts** e no **TikTok** (reaproveitando o Reel do dia).

## Como usar (o jeito fácil) ✨

Você só faz isto **uma vez**, na página **"Meu texto e logo"** do painel:

1. Envia o **logo** da E10.
2. Escreve um **texto** de como quer o conteúdo: como devem ser as fotos, os vídeos, o estilo,
   os assuntos, o que não falar e quantos posts por dia.
3. Clica em **🚀 Configurar tudo**.

O agente **Diretor de Criação** lê o seu texto, olha o logo, pesquisa a E10 na internet e configura
sozinho: cores (tiradas do logo), estilo das artes, fotos e vídeos reais, tipos de post e horários.
Daí para frente os agentes criam e postam **todos os dias sem você fazer nada**.
Se a E10 mudar algo, você só edita o texto e clica de novo.

![Meu texto e logo](docs/telas/meu-texto-e-logo.png)

Estilos de arte que o Diretor pode escolher (aqui com um logo de exemplo):
![Estilos](docs/exemplos/estilos.jpg)

> **Fotos e vídeos reais** vêm do [Pixabay](https://pixabay.com/api/docs/) ou do Pexels (gratuitos,
> uso comercial liberado). Crie a chave grátis e cole em **Configurações**. Sem ela, as artes usam
> fundos com as cores da marca.
>
> O Claude **não gera** imagem, vídeo, voz nem música: ele cria os textos, roteiros e decisões.
> Quem desenha as artes e monta os vídeos é o próprio sistema.

## É um site 🌐

O sistema é um **site (painel web)** que fica ligado 24h na sua VPS. Você acessa pelo
navegador do computador ou do celular em `https://seu-dominio` (com usuário e senha).
Não é um .exe: se fosse um programa no seu PC, ele só postaria com o PC ligado.

### Páginas do painel
| Página | Para que serve |
|---|---|
| 🏠 **Início** | Resumo, status das conexões e botões "Gerar conteúdo de hoje/amanhã" |
| 📋 **Fila de posts** | Ver cada post antes de ir ao ar: aprovar, rejeitar, publicar agora |
| ✏️ **Editar post** | Mudar textos das artes, legenda, hashtags e horário (a arte é refeita na hora) ou pedir uma nova versão para a IA |
| 🔥 **Tendências** | O que o Caçador encontrou de viral em telecom |
| 🎨 **Marca e visual** | Dados da E10, serviços, vantagens, tom de voz, proibições, **cores (com prévia ao vivo)** e **logo** |
| 🗓️ **Agenda e horários** | Quantos posts por dia, horários e tipos de conteúdo de cada horário |
| 🧩 **Tipos de conteúdo** | Criar/editar tipos de post (ex.: "Depoimento", "Promoção do mês") e a instrução que a IA recebe |
| ⚙️ **Configurações** | Chave do Claude, conta do Instagram, modo teste, aprovação manual, músicas dos Reels, testar conexões |

Tudo que você altera no painel vale **na hora** e fica salvo em `data/config/`
(os arquivos de `config/` são só os valores iniciais de fábrica).

![Início](docs/telas/inicio.png)

## Como funciona: os agentes (um por setor)

| Agente | Setor | O que faz |
|---|---|---|
| 🎬 **Diretor de Criação** (`agents/diretor.py`) | Direção | Lê o seu texto + logo, pesquisa a E10 e configura marca, cores, estilos, fotos/vídeos, tipos de post e agenda |
| 🧭 **Estrategista** (`agents/estrategista.py`) | Planejamento | Monta a pauta do dia a partir da `agenda.yaml`, escolhe temas sem repetir os anteriores |
| 🔎 **Caçador de Tendências** (`agents/cacador.py`) | Pesquisa | Pesquisa na web o que está viralizando em telecom e sugere como a E10 pode recriar |
| ✍️ **Redator** (`agents/redator.py`) | Copy | Escreve o texto das artes, legendas, hashtags e roteiros dos reels |
| ✅ **Revisor** (`agents/revisor.py`) | Qualidade | Barra promessas falsas, números inventados, erros de português e o que estiver na lista "proibido" |
| 🎨 **Designer** (`agents/designer.py`) | Arte | Gera as imagens com cores/logo da E10 em 4 estilos (foto, degradê, claro, bloco) |
| 📷 **Banco de imagens** (`agents/banco_imagens.py`) | Acervo | Busca fotos e vídeos reais no Pexels seguindo a sua direção de imagem |
| 🎞️ **Editor de Vídeo** (`agents/editor_video.py`) | Vídeo | Monta o Reel MP4: vídeos reais com o texto por cima (ou artes animadas), transições e música |
| 📤 **Publicador** (`agents/publicador.py`) | Publicação | Posta no horário certo pela API oficial do Instagram |

Os agentes usam o **Claude** (API da Anthropic) como cérebro. O fluxo diário:

```
12:00  Caçador procura tendências de telecom
14:00  Estrategista → Redator → Revisor → Designer → Editor de Vídeo
       (produz TODO o conteúdo do dia seguinte e coloca na fila)
       Você aprova no painel (ou deixa automático)
Dia seguinte: Publicador posta cada item no horário
```

### Agenda padrão (edite em `config/agenda.yaml`)

| Horário | Formato | Conteúdo |
|---|---|---|
| 08:30 | Story | Frase de vendas |
| 11:30 | Feed/Carrossel | Rodízio: vantagens da E10, dica de vendas (carrossel), frase, o que a E10 faz, curiosidade telecom |
| 12:30 | Story | Dica rápida |
| 15:30 | Story | O que a E10 faz |
| 18:30 | Reel | Rodízio: dica de vendas, tendência telecom, vantagens da E10 |
| 20:00 | Story | Chamada para ação |

Exemplos gerados (modo demonstração): [`docs/exemplos/`](docs/exemplos/)

## ⚠️ Sobre repostar vídeos virais

Baixar e repostar vídeo de outra pessoa sem autorização **viola direitos autorais**
e as regras do Instagram/TikTok/YouTube (pode derrubar alcance ou até a conta).
Por isso o sistema faz assim:

1. **Caçador** encontra o vídeo viral e explica por que viralizou;
2. o Reel de "tendência" **recria a ideia com conteúdo próprio da E10**;
3. se você **tiver autorização** do criador, coloque o vídeo em
   `data/repost_autorizado/video.mp4` + `video.txt` (1ª linha = crédito, ex. `@criador`;
   demais linhas = legenda). Ele entra na fila com o crédito e sempre pede sua aprovação.

## O que você precisa me enviar / preencher

Tudo isso pode ser preenchido direto no painel (página **Marca e visual**):

1. **Dados da marca** — descrição real da E10,
   serviços, vantagens, provas sociais (números reais), @, site, WhatsApp e **cores**.
   Os agentes só afirmam sobre a E10 o que estiver nesse arquivo.
2. **Logo** em PNG com fundo transparente → `assets/logo.png`
3. (Opcional) **Músicas sem direitos autorais** → `assets/musicas/*.mp3`
4. Chave da API do Claude e acesso ao Instagram (abaixo).

## Configuração

### 1. Chave do Claude
Crie em <https://platform.claude.com> → *API keys* e cole em **Configurações** no painel
(ou em `ANTHROPIC_API_KEY` no `.env`).
Sem a chave o sistema roda em **modo demonstração** (textos de exemplo fixos).

### 2. Instagram (só um token, sem Página do Facebook)
1. A conta do Instagram precisa ser **Profissional** (Empresa ou Criador).
2. Em <https://developers.facebook.com> → **Criar app** → caso de uso do **Instagram**.
3. No app: **Instagram → Configuração da API com login do Instagram → Gerar tokens de acesso →
   Adicionar conta** (entre com o Instagram da E10) → **Gerar token** → copie.
4. No painel: **Configurações → Conectar o Instagram** → cole o token → **Conectar**.

O sistema descobre a conta sozinho e **renova o token automaticamente** (ele vence a cada 60 dias).
O passo a passo detalhado também aparece no próprio painel.

> A Meta baixa as imagens/vídeos por URL, por isso o painel precisa de um **endereço público com HTTPS**
> (no Nginx Proxy Manager: um Proxy Host apontando para a porta 8010, com SSL ligado).

### 3. Subir na VPS
```bash
git clone <este repositório> e10post && cd e10post
cp .env.example .env    # preencha
docker compose up -d --build
```
Aponte o DNS do `DOMINIO` (registro A) para o IP da VPS. Painel: `https://SEU_DOMINIO/`
(usuário/senha do `.env`).

### Ver no seu computador antes (opcional)
Com o [Docker Desktop](https://www.docker.com/products/docker-desktop/) instalado (Windows/Mac):
```bash
docker compose up --build app
```
Abra <http://localhost:8000> (usuário/senha do `.env`). Funciona tudo, menos publicar no
Instagram de verdade (a Meta precisa de um endereço público com HTTPS, que é a VPS).

### 4. Ligando de verdade (recomendado em etapas, em **Configurações**)
1. Modo teste ✅ + Aprovação manual ✅ → veja alguns dias de conteúdo no painel.
2. Modo teste ❌ + Aprovação manual ✅ → publica só o que você aprovar.
3. Modo teste ❌ + Aprovação manual ❌ → 100% automático (o Revisor continua barrando problemas).

## Comandos úteis
```bash
docker compose exec app python -m e10post gerar 2026-12-15   # gera um dia específico
docker compose exec app python -m e10post tendencias         # caça tendências agora
docker compose exec app python -m e10post fila               # lista a fila
docker compose logs -f app                                    # acompanha os agentes
```

Rodar local sem Docker: `python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && python -m e10post gerar`
Testes: `pytest`

## Quem faz o quê (IAs)
- **Gemini** (Google, plano grátis): escreve os textos dos posts e pesquisa tendências com a busca do Google.
- **Claude**: vídeos (roteiro, fala do locutor e clima da trilha) e a leitura do seu briefing. Reserva automática se o Gemini falhar.
- **OpenAI (gpt-image)**: cria a imagem exclusiva do feed, dos stories e da capa do carrossel, cada post num estilo diferente.
Tudo é configurado em Configurações. Sem a chave de uma delas, o sistema usa as outras (ou o banco de fotos).


## 📊 Uso e qualidade das IAs

Menu **📊 Uso das IAs** responde 3 perguntas:

1. **Estão funcionando?** Um cartão por IA (Gemini, Claude, OpenAI, voz): verde = última chamada deu certo, vermelho = deu erro (com o motivo), botão "Testar agora". Mostra também quantas vezes o Claude cobriu uma falha do Gemini.
2. **Estão gastando pouco?** Gasto de hoje, do mês, previsão para 30 dias e custo por post. O custo do Claude é exato (tokens que a API informa); o da OpenAI é estimativa pelo preço por imagem; Gemini grátis e voz grátis = US$ 0.
3. **O conteúdo está bom?** Cada post fica marcado com quem escreveu o texto e de onde veio a imagem. A tabela compara aprovação do Revisor e views/likes/comentários reais do Instagram por grupo (Texto: Gemini x Claude; Imagem: IA x banco de fotos; estilo de arte).

O Início mostra o gasto do mês.


## 🎞️ Vídeos animados (motion graphics 2D)

**Todo Reel e YouTube Short é animado** (dá para desligar em 🗓️ Agenda → Vídeos animados). O Claude é o diretor:
olha as tendências do Caçador, os posts campeões da conta e o que já foi feito, e decide tema, formato viral
(POV, quiz, conversa de WhatsApp, mito x verdade, cliente bravo, técnico para iniciante…) e roteiro de 25 a 45 s.

Cenas disponíveis: gancho, número animado, lista, etapas (SPIN), objeção, certo x errado, história com foto, frase,
**conversa de WhatsApp**, **ligação de cliente**, **quiz com contagem 3-2-1**, **gráfico de barras**, **fluxo**
(ex.: provedor → fibra → ONU → roteador), **personagens 2D** (cliente e vendedor com emoção: bravo, feliz…) e
**casa em cartoon** (fibra chegando, ONU, roteador soltando Wi-Fi, aparelhos conectando; roteador no armário x
bem posicionado; 2.4 GHz x 5 GHz). Legenda dinâmica palavra por palavra e "punch" na troca de cena.
Assuntos fixos no rodízio além dos de vendas: **cliente bravo/objeções (2D)** e **técnico para vendedor iniciante**.

### O que deixa o vídeo com cara de produção
- **Claude (diretor):** testa 5 ganchos e usa o melhor, define um visual único para o vídeo e diz o que desenhar em cada cena.
- **GPT (ilustrador):** desenha de 3 a 4 cenas por vídeo no mesmo estilo e com os mesmos personagens (a 1ª ilustração vai como referência das outras). Pode ser tela cheia, com câmera em movimento e corte para um plano mais fechado, ou só o personagem recortado, pulando na tela como adesivo.
- **Som:** efeitos criados aqui (sem direito autoral) no tempo da animação: whoosh, impacto, pop das mensagens, tique e ding do quiz.
- **Transições** diferentes a cada troca de cena.
- Se o GPT falhar ou o limite diário de imagens acabar, o vídeo sai com as animações de sempre.
- Ajuste em 🗓️ Agenda → Vídeos animados: quantidade de cenas desenhadas (0 a 6) e efeitos sonoros. Custo aproximado: 4 imagens "Boa" no gpt-image-1 = US$ 0,25 por vídeo.

## 🎥 Meus vídeos (você grava, a IA faz o resto)
No menu 🎥 Meus vídeos, envie o vídeo pronto (MP4/MOV). O sistema converte para o formato das redes, tira a capa,
a IA assiste (imagens + áudio, quando é o Gemini) e escreve título, legenda e hashtags. Ele entra na próxima vaga de
Reel da agenda, no dia/hora que você escolher, ou é publicado na hora. Vai sempre para o Reel e o YouTube Shorts (com a conta conectada); TikTok se estiver ligado.

## 🎨 Artes completas pelo GPT
Em Ajustes → "Como a IA faz a imagem" → **Arte completa**, o GPT cria o post inteiro (layout, foto/ilustração e o título),
sempre no nicho de vendas de provedores, e o sistema só coloca o logo. A direção de arte muda todo dia e é diferente entre
feed, story e capa de carrossel (pôster tipográfico, capa de revista, foto + cor, minimalista, colagem, duotone,
quadro de vendas, foto de celular, 3D, cinema). Nesse modo a qualidade mínima é "Boa".

## ⏳ Produção na véspera e barra de progresso
O conteúdo do dia seguinte é produzido às 14:00 da véspera (mude em 🗓️ Agenda). Se algo der erro, o sistema tenta de novo
sozinho 2 h e 4 h depois. Enquanto produz, aparece no topo do painel uma barra com a etapa atual
("animando a cena 3 de 8", "gravando a locução"...). Se o Gemini estiver lotado (erro 503), ele espera e tenta de novo.

## 🧹 Memória e disco (para não pesar a VPS)
- **Memória:** os vídeos são montados um por vez, com no máximo duas cenas abertas (cerca de 450 MB no total, com qualquer número de cenas).
- **Disco:** todo dia às 04:10 (e ao subir o sistema) são apagados os arquivos dos posts **publicados há mais de 3 dias**. O post continua no histórico, com o link. O que está na fila, com erro ou só simulado não é apagado. Fotos e vídeos de banco e imagens de IA baixados há mais de 7 dias também saem.

## 🎼 Trilhas originais (sem direito autoral)

O **Compositor** cria músicas instrumentais exclusivas (corporativa, motivacional, animada, calma, tensa, divertida; 2 de cada, ~80 s), sintetizadas nota por nota no próprio servidor. São da marca: sem direito autoral de terceiros e sem risco de Content ID no YouTube/Instagram. Elas são criadas sozinhas na primeira vez que o sistema sobe (uns 2 minutos) e podem ser ouvidas/refeitas em **Configurações → Músicas**. Músicas enviadas por você têm prioridade no mesmo clima.

## Voz e música dos vídeos
Cada Reel tem **locução** (o Redator escreve a fala de cada cena) e **música de fundo**.
- Voz padrão: neural da Microsoft, grátis (Antônio, Francisca, Thalita, Macério). Opcional: ElevenLabs.
- A cena dura o tempo da fala; a música abaixa sozinha quando a voz fala; volume final em -14 LUFS.
- Músicas: envie MP3 livres de direitos em Configurações (Biblioteca de Áudio do YouTube, Pixabay Music).
- Trocou o logo? As cores seguem o logo novo. Use **Início → Refazer fila** para atualizar o que ainda não foi publicado.

## YouTube Shorts e TikTok (só vídeo)
Painel → **📺 YouTube e TikTok**. Para economizar, os dois postam **o mesmo vídeo do Reel do Instagram**
do dia (nenhum vídeo extra é criado, nenhuma IA a mais é gasta). Dia sem Reel = eles não postam.

- **YouTube**: crie um projeto no console.cloud.google.com, ative a *YouTube Data API v3*, crie um
  "ID do cliente OAuth" (Aplicativo da Web) e cole ID + chave no painel → **Conectar YouTube**.
  Projetos novos sobem vídeos como *privados* até a auditoria gratuita do Google.
- **TikTok**: app em developers.tiktok.com com *Login Kit* + *Content Posting API* (Direct Post).
  Exige o painel em HTTPS. Até a auditoria do TikTok, os vídeos saem como *Somente eu*.

O passo a passo completo aparece na própria tela do painel.


## ▶️ YouTube para vender (cliente só clica em Conectar)

Para o cliente final: **📺 YouTube e TikTok → Conectar YouTube** → abre a página do Google → entra na conta do canal → digita o código que aparece no painel → **Permitir**. Não precisa de domínio, HTTPS nem copiar chave.

Para isso funcionar, quem vende/instala cria **um único app do Google** (vale para todos os clientes):

1. console.cloud.google.com → projeto "E10 Post" → ativar **YouTube Data API v3**.
2. Tela de consentimento OAuth → **Externo** → **Publicar aplicativo**.
3. Credenciais → ID do cliente OAuth → tipo **TVs e dispositivos de entrada limitada**.
4. Coloque `YOUTUBE_CLIENT_ID` e `YOUTUBE_CLIENT_SECRET` no `.env` de cada instalação (o cliente nunca vê).

Antes de vender em escala (regras do Google, não dá para pular):
- **Verificação do app** (o escopo do YouTube é "sensível"): pede site, política de privacidade, termos e um vídeo mostrando o uso. Até ser verificado, aparece "Google não verificou este app" (dá para seguir em Avançado → Acessar) e o limite é de 100 contas.
- **Auditoria da API do YouTube** (formulário "YouTube API Services – Audit and Quota Extension"): até aprovar, os vídeos enviados ficam **privados**. A aprovação também aumenta a cota diária, que é dividida entre todos os clientes do mesmo app.

## Próximas ideias
- Relatório semanal de desempenho (insights do Instagram) para o Estrategista aprender
  o que funciona; imagens com fotos reais da E10; legendas/narração nos reels.
