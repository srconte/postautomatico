"""Orquestrador: coordena os agentes para produzir o conteúdo de um dia.

Estrategista -> Redator -> Revisor -> Designer -> (Editor de Vídeo) -> fila
"""
from __future__ import annotations

import logging
import shutil
import threading
import time
from datetime import date, datetime, timedelta

from . import db, progresso, uso
from .agents import banco_imagens, designer, editor_video, estrategista, ilustrador, locutor, redator, revisor
from .config import agenda, e_motion, marca, reel_animado, settings

log = logging.getLogger(__name__)


def _pasta(dia: date, nome: str):
    return settings().dir_midia / dia.isoformat() / nome


def _busca(slide, i: int, visual: dict) -> str:
    padrao = visual.get("buscas_padrao") or []
    return slide.busca_imagem or (padrao[i % len(padrao)] if padrao else "")


def _usar_ia(post: db.Post) -> bool:
    if not ilustrador.disponivel():
        return False
    if settings().fonte_imagens == "misto":
        return (post.id or 0) % 2 == 0  # metade IA, metade banco de fotos
    return True


def escolher_direcao_post(post: db.Post, dia: date) -> tuple[str, str]:
    """Mantém a direção de arte do post ao refazer; senão, a do dia/formato."""
    anterior = (post.conteudo.get("estilo_arte") or "").removeprefix("Arte completa: ")
    for nome, direcao in ilustrador.DIRECOES_ARTE:
        if nome == anterior:
            return nome, direcao
    return ilustrador.escolher_direcao(dia, post.formato)


def escolher_estilo(post: db.Post) -> str:
    estilos = marca().get("visual", {}).get("estilos") or ["gradiente"]
    return estilos[(post.id or 0) % len(estilos)]


_um_por_vez = threading.RLock()  # dois vídeos sendo montados juntos estouram a memória do servidor


def renderizar(post: db.Post, conteudo: redator.Conteudo) -> db.Post:
    """(Re)gera as artes e o vídeo de um post a partir do conteúdo (um post por vez; os outros esperam)."""
    with _um_por_vez:
        return _renderizar(post, conteudo)


def _renderizar(post: db.Post, conteudo: redator.Conteudo) -> db.Post:
    dia = datetime.fromisoformat(post.agendado_para).date()
    pasta = _pasta(dia, f"{post.id:05d}_{post.formato if post.plataforma == 'instagram' else post.plataforma}")
    if pasta.exists():
        shutil.rmtree(pasta)
    visual = marca().get("visual", {})
    estilo = post.conteudo.get("estilo") or escolher_estilo(post)
    post.conteudo["estilo"] = estilo
    if reel_animado(post.pilar, post.formato):  # vídeo animado (motion graphics)
        post.conteudo["estilo"] = "motion"
        return _finalizar(post, conteudo, renderizar_motion(conteudo, pasta))

    progresso.detalhe("🎨 criando a imagem" if post.formato != "reel" else "🎬 preparando as cenas", 0.3)
    fotos: list = []
    arte_ia = None
    # Imagem exclusiva criada por IA (OpenAI) para feed, story e capa do carrossel
    if post.formato in ("feed", "story", "carrossel") and _usar_ia(post) and conteudo.slides:
        s0 = conteudo.slides[0]
        cena = getattr(s0, "cena_imagem", "") or s0.busca_imagem or s0.titulo
        if settings().imagens_ia_modo != "fundo":  # o GPT faz a arte inteira; o sistema só põe o logo
            nome, direcao = escolher_direcao_post(post, dia)
            arte_ia = ilustrador.gerar_arte(s0.titulo, s0.texto, cena, direcao, post.formato)
            if arte_ia:
                post.conteudo["estilo_arte"] = f"Arte completa: {nome}"
    if arte_ia is None and post.formato in ("feed", "story", "carrossel") and _usar_ia(post) and conteudo.slides:
        s0 = conteudo.slides[0]
        cena = getattr(s0, "cena_imagem", "") or s0.busca_imagem or s0.titulo
        arte = post.conteudo.get("estilo_arte") or ""
        arte = (arte if arte and not arte.startswith("Arte completa") else "") or ilustrador.escolher_estilo((post.id or 0) * 7 + len(s0.titulo))
        imagem = ilustrador.gerar(cena, arte)
        if imagem:
            estilo = post.conteudo["estilo"] = "foto"
            post.conteudo["estilo_arte"] = arte
            fotos = [imagem]
    if not fotos and estilo == "foto" and visual.get("usar_fotos", True) and banco_imagens.disponivel():
        usadas: set[str] = set()
        qtd = 1 if post.formato == "carrossel" else len(conteudo.slides)
        fotos = [banco_imagens.buscar_foto(_busca(s, i, visual), True, usadas)
                 for i, s in enumerate(conteudo.slides[:qtd])]
    if arte_ia:
        artes = designer.criar_artes(conteudo, post.formato, pasta, estilo, [])
        designer.finalizar_arte(arte_ia, post.formato, artes[0])
        post.conteudo["imagem_fonte"] = "ia"
        return _finalizar(post, conteudo, artes)
    if post.formato != "reel":
        post.conteudo["imagem_fonte"] = ("ia" if post.conteudo.get("estilo") == "foto" and fotos
                                         and "ia_imagens" in str(fotos[0]) else "banco" if any(fotos) else "arte")
    artes = designer.criar_artes(conteudo, post.formato, pasta, estilo, fotos)
    midias = list(artes)
    if post.formato == "reel":
        cenas = [editor_video.Cena(imagem=a) for a in artes]
        if visual.get("usar_videos") and banco_imagens.disponivel():
            usados: set[str] = set()
            textos = designer.legendas_video(conteudo, pasta)
            for i, (c, s) in enumerate(zip(cenas, conteudo.slides)):
                c.video = banco_imagens.buscar_video(_busca(s, i, visual), usados)
                c.texto = textos[i]
        for i, (c, s) in enumerate(zip(cenas, conteudo.slides)):
            progresso.detalhe(f"🎙️ gravando a locução ({i + 1} de {len(cenas)})", 0.5 + 0.2 * i / len(cenas))
            fala = getattr(s, "fala", "") or f"{s.titulo}. {s.texto}"
            c.voz = locutor.narrar(fala, pasta / f"voz_{i + 1:02d}.mp3")
        trilha = editor_video.escolher_musica(getattr(conteudo, "clima_musica", ""))
        progresso.detalhe("🎬 juntando cenas, voz e música", 0.75)
        midias.append(editor_video.montar_cenas(cenas, pasta / "reel.mp4", trilha))
    return _finalizar(post, conteudo, midias)


def _finalizar(post: db.Post, conteudo: redator.Conteudo, midias: list) -> db.Post:
    post.midias = [m.relative_to(settings().dir_midia).as_posix() for m in midias]
    post.titulo, post.legenda = conteudo.titulo, conteudo.legenda
    post.conteudo = {**post.conteudo, **conteudo.model_dump()}
    return db.salvar(post)


def cena_motion(s) -> dict:
    """Slide do roteiro -> dados da cena animada."""
    tipo = getattr(s, "tipo_cena", "") or "frase"
    itens = list(getattr(s, "itens", []) or [])
    c = {"tipo": tipo, "titulo": s.titulo, "texto": s.texto, "numero": getattr(s, "numero", ""),
         "itens": itens, "rotulo": getattr(s, "rotulo", ""), "fonte_dado": getattr(s, "fonte_dado", "")}
    if tipo == "objecao":
        c["objecao"] = itens[0] if itens else s.titulo
        c["resposta"] = s.texto
        if not itens:
            c["titulo"] = "Quando o cliente diz..."
    if tipo == "comparacao":
        c["rotulos"] = [r.strip() for r in (c["rotulo"] or "Errado|Certo").split("|")][:2]
    return c


def ilustrar_cenas(conteudo: redator.Conteudo, limite: int) -> dict[int, tuple]:
    """O GPT desenha até 'limite' cenas do vídeo: {nº da cena: (arquivo, 'fundo' ou 'recorte')}.

    Começa pelo gancho (é o que segura a pessoa) e usa a 1ª ilustração como referência das outras, para os
    personagens e o estilo serem os mesmos no vídeo todo. Se a IA falhar, o vídeo sai com as animações de sempre.
    """
    slides = conteudo.slides
    if limite <= 0 or not slides or not ilustrador.disponivel():
        return {}
    pedidas = [i for i, s in enumerate(slides) if s.tipo_cena in redator.CENAS_ILUSTRADAS and s.cena_imagem]
    if not pedidas:  # roteiro antigo ou sem a descrição: pelo menos o gancho e as cenas de história
        pedidas = [i for i, s in enumerate(slides) if s.tipo_cena in ("gancho", "historia")]
    prontas: dict[int, tuple] = {}
    referencia, falhas = None, 0
    pedidas = pedidas[:limite]
    for n, i in enumerate(pedidas):
        s = slides[i]
        progresso.detalhe(f"🎨 o GPT está desenhando as cenas ({n + 1} de {len(pedidas)})", 0.22 + 0.1 * n / len(pedidas))
        modo = "recorte" if s.imagem_modo == "recorte" and s.tipo_cena in ("gancho", "frase") else "fundo"
        cena = s.cena_imagem or f"{s.titulo}. {s.texto}"
        arq = ilustrador.gerar_cena_video(cena, conteudo.estilo_visual, modo == "recorte", referencia, s.tipo_cena)
        if not arq and modo == "recorte":  # nem todo modelo aceita fundo transparente
            modo = "fundo"
            arq = ilustrador.gerar_cena_video(cena, conteudo.estilo_visual, False, referencia, s.tipo_cena)
        if arq:
            prontas[i] = (arq, modo)
            referencia = referencia or arq
        else:
            falhas += 1
            if falhas >= 2:  # limite do dia, sem crédito...: não insiste
                break
    return prontas


def renderizar_motion(conteudo: redator.Conteudo, pasta) -> list:
    """Vídeo animado: locução por cena, cada cena animada no tempo da fala, música com ducking."""
    from .agents import animador
    slides = conteudo.slides
    cenas_v = []
    for i, s in enumerate(slides):
        progresso.detalhe(f"🎙️ gravando a locução ({i + 1} de {len(slides)})", 0.3 + 0.15 * i / len(slides))
        fala = getattr(s, "fala", "") or f"{s.titulo}. {s.texto}"
        cenas_v.append(editor_video.Cena(imagem=pasta / f"capa_{i + 1:02d}.jpg",
                                         voz=locutor.narrar(fala, pasta / f"voz_{i + 1:02d}.mp3")))
    duracoes, inicios, vozes = editor_video.tempos(cenas_v)
    from .config import config_motion
    cfg = config_motion()
    legendas, efeitos = bool(cfg.get("legendas", True)), bool(cfg.get("efeitos", True))
    ilustracoes = ilustrar_cenas(conteudo, int(cfg.get("ilustracoes", 4) or 0))
    total = inicios[-1] + duracoes[-1]
    capas, fundo = [], None
    for i, (s, cv) in enumerate(zip(slides, cenas_v)):
        dados = cena_motion(s)
        foto, modo = ilustracoes.get(i, (None, "fundo"))
        if dados["tipo"] == "historia" and not foto and banco_imagens.disponivel():
            foto = banco_imagens.buscar_foto(s.busca_imagem or "sales team", True, set())
        if i in ilustracoes and modo == "fundo":
            fundo = foto  # as próximas cenas acontecem "no mesmo lugar" (desfocado atrás)
        progresso.detalhe(f"🎞️ animando a cena {i + 1} de {len(slides)}", 0.45 + 0.4 * i / len(slides))
        fala = (getattr(s, "fala", "") or "") if legendas else ""
        voz_dur = editor_video._duracao_audio(cv.voz) if fala and cv.voz else 0.0
        cv.video = animador.renderizar_cena(dados, duracoes[i], pasta / f"cena_{i + 1:02d}.mp4",
                                            inicio_global=inicios[i], total=total, foto=foto, semente=i,
                                            fala=fala, voz_inicio=vozes[i] - inicios[i], voz_duracao=voz_dur,
                                            modo=modo, fundo=fundo)
        cv.efeitos = animador.efeitos_da_cena(dados, duracoes[i]) if efeitos else None
        capas.append(animador.capa(dados, cv.imagem, foto, modo, fundo))
    trilha = editor_video.escolher_musica(getattr(conteudo, "clima_musica", "") or "corporativa")
    progresso.detalhe("🎬 juntando cenas, voz e música", 0.88)
    video = editor_video.montar_cenas(cenas_v, pasta / "reel.mp4", trilha)
    for f in pasta.glob("cena_*.mp4"):
        f.unlink(missing_ok=True)  # só o vídeo final fica guardado
    return [capas[0], video]


def _status_pos_revisao(post: db.Post, parecer) -> None:
    post.revisao = "\n".join(parecer.problemas)
    if not parecer.aprovado:
        post.status = db.AGUARDANDO
        post.revisao = "REPROVADO PELO REVISOR:\n" + post.revisao
    else:
        post.status = db.AGUARDANDO if settings().aprovacao_manual else db.APROVADO


def produzir(pauta: estrategista.Pauta, dia: date) -> db.Post:
    quando = estrategista.horario_para_iso(dia, pauta.horario)
    uso.ultimo_texto = ""
    progresso.detalhe("✍️ escrevendo o texto" + (" e o roteiro" if pauta.formato == "reel" else ""), 0.05)
    conteudo = redator.escrever(pauta)
    quem = uso.ultimo_texto or ("exemplo fixo" if not settings().tem_ia else "")
    progresso.detalhe("🔎 revisando o texto", 0.2)
    conteudo, parecer = revisor.revisar(pauta.formato, conteudo)
    post = db.salvar(db.Post(plataforma=pauta.plataforma, formato=pauta.formato, pilar=pauta.pilar,
                             agendado_para=quando, titulo=conteudo.titulo,
                             conteudo={"tema": pauta.tema, "angulo": pauta.angulo, "referencia": pauta.referencia,
                                       "inspiracao": pauta.inspiracao, "ia_texto": quem}))
    _status_pos_revisao(post, parecer)
    return _renderizar_ou_marcar(post, conteudo)


def _renderizar_ou_marcar(post: db.Post, conteudo: redator.Conteudo) -> db.Post:
    """Se a arte/vídeo falhar, o post fica como ERRO (com o motivo), e não como um rascunho vazio."""
    try:
        return renderizar(post, conteudo)
    except Exception as e:
        post.conteudo = {**post.conteudo, **conteudo.model_dump()}
        post.titulo, post.legenda = conteudo.titulo, conteudo.legenda
        post.status, post.midias = db.ERRO, []
        post.erro = f"Não consegui criar a {'arte' if post.formato != 'reel' else 'mídia do vídeo'}: " \
                    f"{type(e).__name__}: {str(e)[:300]}. Clique em “Tentar criar de novo”."
        db.salvar(post)
        raise


def refazer_midia(post: db.Post) -> db.Post:
    """Tenta de novo criar a arte/vídeo de um post que ficou sem mídia (mesmo texto)."""
    post.erro = ""
    if not post.conteudo.get("slides"):
        # o texto/roteiro nunca chegou a ser guardado (falhou antes): a IA escreve de novo, mesmo assunto
        post = refazer_com_ia(post)
    else:
        post = _renderizar_ou_marcar(post, conteudo_do_post(post))
    if post.status == db.ERRO or post.status == db.RASCUNHO:
        post.status = db.AGUARDANDO if settings().aprovacao_manual else db.APROVADO
        post = db.salvar(post)
    return post


def refazer_com_ia(post: db.Post, instrucao: str = "") -> db.Post:
    """Pede ao Redator uma nova versão do post (mesmo horário/formato)."""
    c = post.conteudo
    pauta = estrategista.Pauta(plataforma=post.plataforma, formato=post.formato, pilar=post.pilar,
                               horario=post.agendado_para[11:16], tema=c.get("tema", ""),
                               angulo=(c.get("angulo", "") + (f"\nPEDIDO DO GESTOR: {instrucao}" if instrucao else "")),
                               referencia=c.get("referencia", ""), inspiracao=c.get("inspiracao", ""))
    uso.ultimo_texto = ""
    conteudo = redator.escrever(pauta)
    if uso.ultimo_texto:
        post.conteudo["ia_texto"] = uso.ultimo_texto
    conteudo, parecer = revisor.revisar(post.formato, conteudo)
    _status_pos_revisao(post, parecer)
    return _renderizar_ou_marcar(post, conteudo)


def refazer_fila(com_ia: bool = False) -> int:
    """Refaz artes e vídeos de tudo que ainda não foi publicado, com o logo/cores/voz atuais.

    com_ia=True: o Redator reescreve os textos (e o roteiro de locução dos reels).
    As cópias do Reel no YouTube/TikTok são atualizadas com o vídeo novo.
    """
    pendentes = [p for p in db.listar(limite=1000) if p.status in (db.AGUARDANDO, db.APROVADO, db.ERRO, db.RASCUNHO)
                 and p.pilar not in ("repost_autorizado", "meu_video")]
    feitos = 0
    proprios = [p for p in pendentes if "copia_do_post" not in p.conteudo]
    progresso.iniciar("Refazendo os posts da fila", max(1, len(proprios)))
    for n, p in enumerate(proprios):
        progresso.etapa(f"Post #{p.id} · {p.formato} de {p.agendado_para[8:10]}/{p.agendado_para[5:7]} "
                        f"({n + 1} de {len(proprios)})", n)
        try:
            if com_ia and settings().tem_ia:
                refazer_com_ia(p)
            else:
                renderizar(p, conteudo_do_post(p))
            feitos += 1
        except Exception:
            log.exception("Falha refazendo o post %s", p.id)
    for copia in [p for p in pendentes if "copia_do_post" in p.conteudo]:
        reel = db.buscar(copia.conteudo["copia_do_post"])
        if not reel or not any((settings().dir_midia / m).exists() for m in reel.midias):
            continue  # sem o vídeo do Reel (ex.: já limpo do servidor), a cópia fica com o arquivo que tem
        dia = datetime.fromisoformat(copia.agendado_para).date()
        pasta = _pasta(dia, f"{copia.id:05d}_{copia.plataforma}")
        shutil.rmtree(pasta, ignore_errors=True)
        pasta.mkdir(parents=True, exist_ok=True)
        copia.midias = []
        for m in reel.midias:
            origem = settings().dir_midia / m
            if origem.exists():
                shutil.copy2(origem, pasta / origem.name)
                copia.midias.append((pasta / origem.name).relative_to(settings().dir_midia).as_posix())
        copia.titulo, copia.legenda = reel.titulo, reel.legenda
        db.salvar(copia)
        feitos += 1
    log.info("Fila refeita: %d posts", feitos)
    progresso.terminar(f"✅ {feitos} posts refeitos")
    return feitos


def conteudo_do_post(post: db.Post) -> redator.Conteudo:
    c = post.conteudo
    return redator.Conteudo(titulo=post.titulo, slides=c.get("slides", []), legenda=post.legenda,
                            hashtags=c.get("hashtags", []), clima_musica=c.get("clima_musica", ""),
                            estilo_visual=c.get("estilo_visual", ""), estrategia=c.get("estrategia", ""),
                            ganchos=c.get("ganchos", []))


def importar_reposts(dia: date) -> list[db.Post]:
    """Vídeos com autorização do criador colocados em data/repost_autorizado/.

    Para cada video.mp4, crie video.txt com:  1ª linha = crédito (ex: @criador),
    demais linhas = legenda. Sempre exige aprovação manual no painel.
    """
    origem = settings().dir_dados / "repost_autorizado"
    criados = []
    for mp4 in sorted(origem.glob("*.mp4")):
        txt = mp4.with_suffix(".txt")
        linhas = txt.read_text(encoding="utf-8").splitlines() if txt.exists() else []
        if not linhas:
            log.warning("Repost %s ignorado: falta o arquivo .txt com o crédito do autor", mp4.name)
            continue
        credito, legenda = linhas[0].strip(), "\n".join(linhas[1:]).strip()
        destino = _pasta(dia, "repost") / mp4.name
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(mp4), destino)
        txt.unlink()
        post = db.Post(plataforma="instagram", formato="reel", pilar="repost_autorizado",
                       agendado_para=estrategista.horario_para_iso(dia, agenda().get("horario_repost", "21:00")),
                       titulo=f"Repost {credito}", legenda=f"{legenda}\n\n🎥 Créditos: {credito}".strip(),
                       midias=[destino.relative_to(settings().dir_midia).as_posix()],
                       conteudo={"hashtags": []}, status=db.AGUARDANDO,
                       revisao="Repost: confirme que você tem autorização do criador.")
        criados.append(db.salvar(post))
    return criados


def gerar_dia(dia: date | None = None, incluir_passados: bool = False) -> list[db.Post]:
    agora = datetime.now(settings().fuso)
    dia = dia or agora.date()
    log.info("Gerando conteúdo de %s", dia)
    feitos: list[db.Post] = []
    relatorio: list[dict] = []

    def anotar(pauta, situacao: str, detalhe: str = ""):
        nome = "Vídeo animado" if reel_animado(pauta.pilar, pauta.formato) and pauta.plataforma == "instagram" else {
            "reel": "Reel", "story": "Story", "feed": "Feed", "carrossel": "Carrossel"}.get(pauta.formato, pauta.formato)
        if pauta.plataforma != "instagram":
            nome = {"youtube": "YouTube Short", "tiktok": "TikTok"}.get(pauta.plataforma, pauta.plataforma)
        relatorio.append({"horario": pauta.horario, "tipo": nome, "situacao": situacao, "detalhe": detalhe[:300]})

    progresso.iniciar(f"Produzindo o conteúdo de {dia.strftime('%d/%m')}", 1)
    progresso.etapa("🧠 Estrategista planejando os assuntos do dia")
    try:
        pautas = estrategista.planejar(dia)
    except Exception:
        progresso.terminar("❌ Erro no planejamento (veja os logs)")
        raise
    ordem = sorted(pautas, key=lambda p: p.reaproveitar)
    progresso.iniciar(f"Produzindo o conteúdo de {dia.strftime('%d/%m')}", len(ordem))
    # primeiro o conteúdo próprio; depois os vídeos que reaproveitam o Reel do dia
    for n_item, pauta in enumerate(ordem, start=1):
        progresso.etapa(f"{pauta.horario} · {_nome_pauta(pauta)} ({n_item} de {len(ordem)})", n_item - 1)
        quando = estrategista.horario_para_iso(dia, pauta.horario)
        existente = db.buscar_no_dia(pauta.plataforma, pauta.formato, quando)
        if existente and not existente.midias and existente.status != db.PUBLICADO and not pauta.reaproveitar:
            # ficou sem imagem/vídeo (falhou antes): tenta criar a mídia de novo, com o mesmo texto
            try:
                feitos.append(refazer_midia(existente))
                anotar(pauta, "criado", "mídia refeita (tinha falhado antes)")
            except Exception as e:
                log.exception("Falha refazendo a mídia do post %s", existente.id)
                anotar(pauta, "erro", f"{type(e).__name__}: {e}")
            continue
        if existente:
            anotar(pauta, "ja_existia")
            continue
        if not incluir_passados and datetime.fromisoformat(quando) < agora:
            anotar(pauta, "horario_passou")
            continue  # horário já passou
        try:
            if pauta.reaproveitar:
                # economia: YouTube/TikTok usam o MESMO vídeo do Reel (sem gastar IA de novo)
                reel = _reel_do_dia(dia)
                if reel:
                    feitos.append(_clonar_video(reel, pauta, quando))
                    anotar(pauta, "criado", "mesmo vídeo do Reel")
                else:
                    log.info("Sem Reel em %s: %s não posta hoje", dia, pauta.plataforma)
                    anotar(pauta, "sem_reel")
                continue
            feitos.append(produzir(pauta, dia))
            anotar(pauta, "criado")
        except Exception as e:  # um post com problema não derruba o dia inteiro
            log.exception("Falha produzindo %s %s %s", pauta.plataforma, pauta.formato, pauta.horario)
            anotar(pauta, "erro", f"{type(e).__name__}: {e}")
    feitos += importar_reposts(dia)
    log.info("%d posts criados para %s", len(feitos), dia)
    _salvar_relatorio(dia, sorted(relatorio, key=lambda r: r["horario"]))
    erros = sum(r["situacao"] == "erro" for r in relatorio)
    progresso.terminar(f"✅ {len(feitos)} posts criados" + (f" · ❌ {erros} com erro (veja “Última produção”)" if erros else ""))
    return feitos


def _nome_pauta(pauta) -> str:
    if pauta.plataforma != "instagram":
        return {"youtube": "▶️ YouTube Short (cópia do Reel)", "tiktok": "🎵 TikTok (cópia do Reel)"}.get(pauta.plataforma, "")
    if pauta.formato == "reel":
        return "🎞️ Vídeo animado" if reel_animado(pauta.pilar, pauta.formato) else "🎬 Reel (vídeo)"
    return {"story": "📱 Story", "feed": "🖼️ Post do feed", "carrossel": "🖼️ Carrossel"}.get(pauta.formato, pauta.formato)


def _salvar_relatorio(dia: date, itens: list[dict]) -> None:
    import json
    dados = {"dia": dia.isoformat(), "terminou_em": datetime.now(settings().fuso).isoformat(timespec="minutes"),
             "itens": itens}
    (settings().dir_dados / "ultima_producao.json").write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")


def ultima_producao() -> dict:
    import json
    try:
        return json.loads((settings().dir_dados / "ultima_producao.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _reel_do_dia(dia: date) -> db.Post | None:
    for p in db.listar(limite=500):
        if (p.plataforma == "instagram" and p.formato == "reel" and p.agendado_para.startswith(dia.isoformat())
                and p.status != db.REJEITADO and any(m.endswith(".mp4") for m in p.midias)):
            return p
    return None


def _clonar_video(reel: db.Post, pauta: estrategista.Pauta, quando: str) -> db.Post:
    """Mesmo vídeo do Reel, publicado também no YouTube Shorts / TikTok."""
    status = reel.status if reel.status in (db.AGUARDANDO, db.APROVADO) else db.AGUARDANDO
    post = db.salvar(db.Post(plataforma=pauta.plataforma, formato="reel", pilar=reel.pilar, agendado_para=quando,
                             titulo=reel.titulo, legenda=reel.legenda,
                             conteudo={**reel.conteudo, "copia_do_post": reel.id}, status=status,
                             revisao=reel.revisao))
    # cópia própria dos arquivos: editar o Reel original não quebra este post
    dia = datetime.fromisoformat(quando).date()
    pasta = _pasta(dia, f"{post.id:05d}_{pauta.plataforma}")
    pasta.mkdir(parents=True, exist_ok=True)
    for m in reel.midias:
        origem = settings().dir_midia / m
        if origem.exists():
            shutil.copy2(origem, pasta / origem.name)
            post.midias.append((pasta / origem.name).relative_to(settings().dir_midia).as_posix())
    return db.salvar(post)


def amanha() -> date:
    return datetime.now(settings().fuso).date() + timedelta(days=1)


def descartar(post: db.Post) -> int:
    """Rejeitado some: apaga o post, os arquivos e as cópias do mesmo vídeo (YouTube/TikTok) não publicadas."""
    alvos = [post] + [p for p in db.listar(limite=2000)
                      if p.conteudo.get("copia_do_post") == post.id and p.status != db.PUBLICADO]
    for p in alvos:
        for m in p.midias:  # só os arquivos deste post; a pasta some se ficar vazia
            arq = settings().dir_midia / m
            arq.unlink(missing_ok=True)
            try:
                arq.parent.rmdir()
            except OSError:
                pass
        db.apagar(p.id)
    return len(alvos)


def limpar_rejeitados() -> int:
    """Apaga os posts que já estavam rejeitados (de antes de rejeitar = apagar)."""
    return sum(descartar(p) for p in db.listar(limite=5000) if p.status == db.REJEITADO and db.buscar(p.id))


DIAS_GUARDAR_MIDIA = 3   # depois de publicado, o arquivo já está no Instagram/YouTube
DIAS_GUARDAR_CACHE = 7   # fotos/vídeos de banco e imagens de IA usados como matéria-prima


def limpar_publicados(dias: int = DIAS_GUARDAR_MIDIA) -> int:
    """Apaga vídeos e imagens dos posts publicados há mais de 'dias' dias. O post fica no histórico, com o link.

    Não mexe no que ainda não saiu de verdade: fila, erros e simulados do modo teste. Devolve os bytes liberados.
    """
    limite = datetime.now(settings().fuso) - timedelta(days=dias)
    raiz, livres, posts = settings().dir_midia, 0, 0
    for p in db.listar(db.PUBLICADO, limite=100_000):
        if not p.midias or not p.publicado_em or p.id_externo.startswith("teste-"):
            continue
        if datetime.fromisoformat(p.publicado_em) > limite:
            continue
        arquivos = {raiz / m for m in p.midias}
        for pasta in {a.parent for a in arquivos}:
            if pasta.name.startswith(f"{p.id:05d}_"):  # pasta só deste post: leva junto locução, capas e sobras
                arquivos |= {a for a in pasta.rglob("*") if a.is_file()}
        for a in arquivos:
            if a.exists():
                livres += a.stat().st_size
                a.unlink()
        for pasta in {a.parent for a in arquivos}:
            while pasta != raiz and raiz in pasta.parents:  # tira as pastas que ficaram vazias
                try:
                    pasta.rmdir()
                except OSError:
                    break
                pasta = pasta.parent
        p.midias = []
        p.conteudo["midia_limpa"] = True
        db.salvar(p)
        posts += 1
    corte = time.time() - DIAS_GUARDAR_CACHE * 86400
    for nome in ("banco", "ia_imagens"):
        for a in (settings().dir_dados / nome).glob("*"):
            if a.is_file() and a.stat().st_mtime < corte:
                livres += a.stat().st_size
                a.unlink()
    if livres:
        log.info("Limpeza: %d posts publicados sem arquivo, %.0f MB liberados", posts, livres / 1e6)
    return livres
