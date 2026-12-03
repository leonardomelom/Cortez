"""Uma rodada da fábrica (o agendador chama a cada 10 min):

  publicar   o Reel cuja hora chegou, direto na API do Instagram
  cortar     a cada 2 h: descobrir lives novas -> skill stream-clips -> clipes na fila
  planejar   reservar um horário para cada clipe bom da fila
  limpar     apagar arquivos locais antigos

Corte e postagem têm travas separadas: um corte longo não atrasa a publicação."""

from __future__ import annotations

import fcntl
import json
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import agenda, descobrir, legenda
from .config import DADOS, Config
from .cortar import ErroCorte, SemMomentos, cortar
from .db import Banco
from .log import log, notificar


@contextmanager
def trava(nome: str, esperar: bool = False):
    """Rende True se pegou a trava; False se outra rodada já está nessa etapa."""
    DADOS.mkdir(parents=True, exist_ok=True)
    fh = open(DADOS / f".trava-{nome}", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | (0 if esperar else fcntl.LOCK_NB))
    except BlockingIOError:
        fh.close()
        yield False
        return
    try:
        yield True
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def banco() -> Banco:
    return Banco(DADOS / "fabrica.db")


def _dt(iso: str) -> datetime:
    d = datetime.fromisoformat(iso)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _agora(cfg: Config) -> datetime:
    return datetime.now(ZoneInfo(cfg["postagem"].get("fuso", "America/Sao_Paulo")))


def avisar_uma_vez(cfg: Config, db: Banco, chave: str, titulo: str, texto: str, horas: float = 6):
    """Notificação do Mac sem repetir o mesmo aviso a cada 10 min."""
    avisos = db.get("avisos", {})
    if time.time() - avisos.get(chave, 0) < horas * 3600:
        return
    avisos[chave] = time.time()
    db.set("avisos", avisos)
    notificar(titulo, texto, cfg["app"].get("notificar_mac", True))


# ---------------------------------------------------------------------------
# 1. descobrir e cortar
# ---------------------------------------------------------------------------
def etapa_cortar(cfg: Config, db: Banco):
    liberados = cfg.streamers_liberados
    if not liberados:
        log("nenhum streamer com permissao = true no config.toml: nada para cortar", "aviso")
        return
    nota_min = int(cfg["cortes"].get("nota_minima_para_postar", 60))
    avisar = cfg["app"].get("notificar_mac", True)
    for s in liberados:
        log(f"procurando lives de {s.nome} ({s.link})...", "passo")
        for live in descobrir.lives_recentes(s, cfg):
            reg = db.live(live["url"])
            acao = descobrir.o_que_fazer(live, reg)
            if not acao:
                log(f"  {live['titulo'][:50]!r}: já cortada", "info")
                continue
            live["feito"] = float(reg["processada_ate"] or 0) if reg else 0.0
            # a live cresceu desde a última vez que a vimos: o áudio guardado pela skill é velho
            audio_velho = reg is not None and float(reg["duracao"] or 0) < live["duracao"] - 60
            tentativas = int(reg["tentativas"] or 0) if reg else 0
            db.salvar_live(live["url"], streamer=s.nome, titulo=live["titulo"],
                           duracao=live["duracao"], ao_vivo=int(live["ao_vivo"]),
                           inicio_ts=live["inicio_ts"], status="cortando")
            try:
                clipes = cortar(live, s, cfg, so_novo=(acao == "novo"), audio_velho=audio_velho)
            except SemMomentos as exc:
                log(f"  {s.nome}: {exc}", "info")
                db.salvar_live(live["url"], status="ok", erro=str(exc), tentativas=0,
                               processada_ate=live["duracao"])
                continue
            except (ErroCorte, OSError, ValueError) as exc:
                log(f"  {s.nome}: {exc}", "erro")
                db.salvar_live(live["url"], status="erro", erro=str(exc)[:500],
                               tentativas=tentativas + 1)
                notificar("Fábrica de Cortes: erro ao cortar", f"{s.nome}: {exc}", avisar)
                continue
            novos = 0
            for c in clipes:
                status = "pronto" if c["nota"] >= nota_min else "abaixo_da_nota"
                novos += db.inserir_clipe(live_url=live["url"], streamer=s.nome,
                                          live_inicio_ts=live["inicio_ts"], status=status, **c)
            bons = sum(1 for c in clipes if c["nota"] >= nota_min)
            log(f"  {s.nome}: {len(clipes)} clipe(s) ({novos} novo(s)), "
                f"{bons} com nota >= {nota_min}", "ok")
            db.salvar_live(live["url"], status="ok", erro=None, tentativas=0,
                           processada_ate=live["duracao"])


def busca_devida(cfg: Config, db: Banco) -> bool:
    ultima = db.get("ultima_busca")
    intervalo = float(cfg["cortes"].get("buscar_a_cada_minutos", 120)) * 60
    return not ultima or time.time() - float(ultima) >= intervalo


# ---------------------------------------------------------------------------
# 2. planejar: reservar horário para os clipes bons
# ---------------------------------------------------------------------------
def etapa_planejar(cfg: Config, db: Banco, simular: bool = False):
    validade = timedelta(hours=float(cfg["postagem"].get("validade_horas", 36)))
    por_nome = {s.nome: s for s in cfg.streamers_liberados}
    agora = _agora(cfg)
    ocupados = [_dt(x) for x in db.horarios_ocupados()]
    for c in db.clipes("pronto"):
        if c["streamer"] not in por_nome:
            if not simular:
                db.atualizar_clipe(c["id"], status="bloqueado",
                                   erro="streamer sem permissao = true no config")
            continue
        vence = _dt(c["criado"]) + validade
        quando = agenda.proximo_horario(ocupados, cfg, agora)
        if quando is None or quando > vence:
            if vence < agora and not simular:
                db.atualizar_clipe(c["id"], status="expirado")
            else:
                log(f"sem horário livre antes de vencer: {c['titulo'][:50]!r}", "aviso")
            continue
        ocupados.append(quando)
        if simular:
            s = por_nome[c["streamer"]]
            texto = legenda.montar(c["legenda"], json.loads(c["hashtags"] or "[]"), s, cfg)
            log(f"[simulação] {quando:%d/%m %H:%M} nota {c['nota']} — {c['titulo']}", "info")
            print("\n".join("      " + linha for linha in texto.splitlines()))
            continue
        db.atualizar_clipe(c["id"], status="agendado", agendado_para=quando.isoformat(), erro=None)
        log(f"na fila para {quando:%d/%m %H:%M} (nota {c['nota']}): {c['titulo']}", "ok")


# ---------------------------------------------------------------------------
# 3. publicar o que chegou a hora
# ---------------------------------------------------------------------------
def etapa_publicar(cfg: Config, db: Banco):
    from .instagram import ContaErrada, ErroInstagram, Instagram

    agora = _agora(cfg)
    atraso_max = timedelta(minutes=float(cfg["postagem"].get("atraso_max_minutos", 60)))
    devidos = sorted((c for c in db.clipes("agendado") if _dt(c["agendado_para"]) <= agora),
                     key=lambda c: c["agendado_para"])
    if not devidos:
        return
    c, resto = devidos[0], devidos[1:]
    for r in resto:  # um por vez: os outros ganham horário novo (respeita o intervalo)
        db.atualizar_clipe(r["id"], status="pronto", agendado_para=None)
    if agora - _dt(c["agendado_para"]) > atraso_max:  # Mac dormindo / desligado na hora
        log(f"perdeu o horário de {c['titulo'][:50]!r} (Mac desligado?): vai para outro horário", "aviso")
        db.atualizar_clipe(c["id"], status="pronto", agendado_para=None)
        return
    s = {x.nome: x for x in cfg.streamers_liberados}.get(c["streamer"])
    if s is None:
        db.atualizar_clipe(c["id"], status="bloqueado", erro="streamer sem permissao = true no config")
        return

    try:
        ig = Instagram(cfg, db)
        try:
            ig.renovar_token()
        except ErroInstagram as exc:
            log(f"não consegui renovar o token agora ({exc}); sigo com o atual", "aviso")
        conta = ig.conferir_conta()
    except ContaErrada as exc:
        db.set("pausado", True)
        log(f"TRAVA DE SEGURANÇA: {exc} — fábrica PAUSADA", "erro")
        notificar("Fábrica de Cortes PAUSADA", str(exc), cfg["app"].get("notificar_mac", True))
        return
    except ErroInstagram as exc:
        log(f"Instagram indisponível, nada publicado agora: {exc}", "erro")
        avisar_uma_vez(cfg, db, "instagram", "Fábrica de Cortes: Instagram", str(exc))
        return

    texto = legenda.montar(c["legenda"], json.loads(c["hashtags"] or "[]"), s, cfg)
    log(f"publicando em @{conta.get('username')}: {c['titulo']}", "passo")
    try:
        cid = c["container_id"]
        if cid:  # tentativa anterior caiu no meio: não publicar duas vezes
            codigo, _ = ig.status(cid)
            if codigo == "PUBLISHED":
                db.atualizar_clipe(c["id"], status="publicado", publicado_em=agora.isoformat(), erro=None)
                log("já estava publicado (tentativa anterior)", "ok")
                return
            if codigo in ("ERROR", "EXPIRED"):
                cid = None
        if not cid:
            cid = ig.criar_container(Path(c["arquivo"]), texto)
            db.atualizar_clipe(c["id"], container_id=cid)
        ig.esperar_container(cid)
        post_id = ig.publicar(cid)
    except ErroInstagram as exc:
        if exc.temporario:
            log(f"falha temporária, tento de novo na próxima rodada: {exc}", "aviso")
            db.atualizar_clipe(c["id"], erro=str(exc)[:500])
            avisar_uma_vez(cfg, db, "publicar", "Fábrica de Cortes: Instagram", str(exc), horas=2)
        else:
            log(f"o Instagram recusou {c['titulo'][:50]!r}: {exc}", "erro")
            db.atualizar_clipe(c["id"], status="erro", erro=str(exc)[:500])
            notificar("Fábrica de Cortes: Reel recusado", str(exc), cfg["app"].get("notificar_mac", True))
        return
    except OSError as exc:  # arquivo local sumiu
        db.atualizar_clipe(c["id"], status="erro", erro=str(exc)[:500])
        log(f"não consegui ler o vídeo: {exc}", "erro")
        return
    link = ig.link(post_id)
    db.atualizar_clipe(c["id"], status="publicado", post_id=post_id, link=link,
                       publicado_em=agora.isoformat(), erro=None)
    log(f"PUBLICADO: {c['titulo']} {link}", "ok")
    notificar("Reel publicado", f"{c['titulo']} {link}", cfg["app"].get("notificar_mac", True))


# ---------------------------------------------------------------------------
# 4. limpeza
# ---------------------------------------------------------------------------
def etapa_limpar(cfg: Config, db: Banco):
    limite = time.time() - float(cfg["app"].get("manter_clipes_dias", 14)) * 86400
    em_uso = {Path(c["arquivo"]).stem for c in db.clipes("pronto", "agendado")}
    for arq in (DADOS / "clipes").glob("*"):
        if arq.stem not in em_uso and arq.stat().st_mtime < limite:
            arq.unlink(missing_ok=True)


def rodar(cfg: Config, simular=False, so_cortar=False, so_postar=False, automatico=False):
    db = banco()
    try:
        _rodar(cfg, db, simular, so_cortar, so_postar, automatico)
    finally:
        db.con.close()


def _rodar(cfg: Config, db: Banco, simular, so_cortar, so_postar, automatico):
    if db.pausado:
        log("a fábrica está PAUSADA (python -m fabrica retomar para voltar)", "aviso")
        return
    if simular:  # corta de verdade, mas só MOSTRA o que seria publicado
        with trava("corte") as ok:
            if not ok:
                raise RuntimeError("já tem um corte em andamento")
            log("=== rodada da fábrica (simulação) ===", "passo")
            etapa_cortar(cfg, db)
        etapa_planejar(cfg, db, simular=True)
        return

    if not so_cortar:
        with trava("postagem") as ok:
            if ok:
                etapa_publicar(cfg, db)
                etapa_planejar(cfg, db)
    if not so_postar and (not automatico or busca_devida(cfg, db)):
        with trava("corte") as ok:
            if ok:
                inicio = time.time()
                log("=== busca de lives e cortes ===", "passo")
                db.set("ultima_busca", time.time())
                etapa_cortar(cfg, db)
                with trava("postagem", esperar=True):
                    etapa_planejar(cfg, db)
                log(f"=== fim dos cortes ({(time.time() - inicio) / 60:.0f} min) ===", "ok")
            elif not automatico:
                log("um corte anterior ainda está rodando", "aviso")
    etapa_limpar(cfg, db)
    db.set("ultima_rodada", datetime.now(timezone.utc).isoformat(timespec="seconds"))
