# E10 Post Automático

Sistema que **cria e publica conteúdo todos os dias** para a E10 Educacional.
Fase 1: **Instagram** (feed, carrossel, stories e reels). A estrutura já está
pronta para **YouTube Shorts** (fase 2) e **TikTok** (fase 3).

## Como funciona: os agentes (um por setor)

| Agente | Setor | O que faz |
|---|---|---|
| 🧭 **Estrategista** (`agents/estrategista.py`) | Planejamento | Monta a pauta do dia a partir da `agenda.yaml`, escolhe temas sem repetir os anteriores |
| 🔎 **Caçador de Tendências** (`agents/cacador.py`) | Pesquisa | Pesquisa na web o que está viralizando em telecom e sugere como a E10 pode recriar |
| ✍️ **Redator** (`agents/redator.py`) | Copy | Escreve o texto das artes, legendas, hashtags e roteiros dos reels |
| ✅ **Revisor** (`agents/revisor.py`) | Qualidade | Barra promessas falsas, números inventados, erros de português e o que estiver na lista "proibido" |
| 🎨 **Designer** (`agents/designer.py`) | Arte | Gera as imagens com as cores/logo da E10 (feed 1080×1350, stories 1080×1920) |
| 🎬 **Editor de Vídeo** (`agents/editor_video.py`) | Vídeo | Transforma o roteiro em Reel MP4 com movimento, transições e música |
| 📤 **Publicador** (`agents/publicador.py`) | Publicação | Posta no horário certo pela API oficial do Instagram |

Os agentes usam o **Claude** (API da Anthropic) como cérebro. O fluxo diário:

```
19:00  Caçador procura tendências de telecom
20:00  Estrategista → Redator → Revisor → Designer → Editor de Vídeo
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

1. **`config/marca.yaml`** — tudo marcado com `PREENCHER`: descrição real da E10,
   serviços, vantagens, provas sociais (números reais), @, site, WhatsApp e **cores**.
   Os agentes só afirmam sobre a E10 o que estiver nesse arquivo.
2. **Logo** em PNG com fundo transparente → `assets/logo.png`
3. (Opcional) **Músicas sem direitos autorais** → `assets/musicas/*.mp3`
4. Chave da API do Claude e acesso ao Instagram (abaixo).

## Configuração

### 1. Chave do Claude
Crie em <https://platform.claude.com> → *API keys* e coloque em `ANTHROPIC_API_KEY` no `.env`.
Sem a chave o sistema roda em **modo demonstração** (textos de exemplo fixos).

### 2. Instagram (API oficial da Meta)
1. A conta do Instagram precisa ser **Profissional (Empresa ou Criador)** e estar
   **vinculada a uma Página do Facebook**.
2. Em <https://developers.facebook.com> crie um app (tipo *Empresa*) e adicione o produto
   **Instagram** (API com login do Facebook).
3. Gere um token com as permissões: `instagram_basic`, `instagram_content_publish`,
   `pages_show_list`, `pages_read_engagement` e troque por um **token de longa duração**
   (ou, melhor, crie um *Usuário do sistema* no Business Manager com token que não expira).
4. Descubra o `IG_USER_ID`: no Graph API Explorer chame
   `GET /me/accounts?fields=instagram_business_account` — é o `id` dentro de `instagram_business_account`.
5. Coloque `IG_USER_ID` e `IG_ACCESS_TOKEN` no `.env` e teste:
   `docker compose exec app python -m e10post testar-instagram`

> A Meta baixa as imagens/vídeos por URL, por isso a VPS precisa de um **domínio com HTTPS**
> (o Caddy do docker-compose faz o certificado automaticamente).

### 3. Subir na VPS
```bash
git clone <este repositório> e10post && cd e10post
cp .env.example .env    # preencha
docker compose up -d --build
```
Aponte o DNS do `DOMINIO` (registro A) para o IP da VPS. Painel: `https://SEU_DOMINIO/`
(usuário/senha do `.env`).

### 4. Ligando de verdade (recomendado em etapas)
1. `MODO_TESTE=1` + `APROVACAO_MANUAL=1` → veja alguns dias de conteúdo no painel.
2. `MODO_TESTE=0` + `APROVACAO_MANUAL=1` → publica só o que você aprovar.
3. `MODO_TESTE=0` + `APROVACAO_MANUAL=0` → 100% automático (o Revisor continua barrando problemas).

Depois de mudar o `.env`: `docker compose up -d`.

## Comandos úteis
```bash
docker compose exec app python -m e10post gerar 2026-12-15   # gera um dia específico
docker compose exec app python -m e10post tendencias         # caça tendências agora
docker compose exec app python -m e10post fila               # lista a fila
docker compose logs -f app                                    # acompanha os agentes
```

Rodar local sem Docker: `python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && python -m e10post gerar`
Testes: `pytest`

## Próximas fases
- **Fase 2 – YouTube Shorts**: reaproveitar o Reel do dia (`platforms/youtube.py`).
- **Fase 3 – TikTok**: Content Posting API (`platforms/tiktok.py`, exige auditoria do app no TikTok).
- Ideias: relatório semanal de desempenho (insights do Instagram) para o Estrategista aprender
  o que funciona; imagens com fotos reais da E10; legendas/narração nos reels.
