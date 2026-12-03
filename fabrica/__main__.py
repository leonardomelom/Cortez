"""Linha de comando da Fábrica de Cortes GTA 6.

    python -m fabrica testar                 confere tudo sem publicar nada
    python -m fabrica conta                  de qual Instagram é o token + cota de posts
    python -m fabrica rodar [--simular]      uma rodada agora (busca lives e corta)
    python -m fabrica status                 fila, publicados e erros
    python -m fabrica pausar | retomar       botão de emergência
    python -m fabrica instalar-agendador [--a-cada 10]
    python -m fabrica remover-agendador
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import agendador, descobrir
from .config import DADOS, ErroConfig, carregar
from .cortar import MODELO_ROSTO, garantir_modelo_rosto, pasta_skill
from .log import log
from .rodar import banco, rodar


def cmd_status(cfg, _):
    db = banco()
    print(f"\nFábrica de Cortes GTA 6 — {'PAUSADA' if db.pausado else 'ligada'}")
    print(f"última rodada: {db.get('ultima_rodada', 'nunca')}")
    print(f"streamers liberados: {', '.join(s.nome for s in cfg.streamers_liberados) or 'nenhum'}")
    print("clipes:", ", ".join(f"{k} {v}" for k, v in sorted(db.contagem().items())) or "nenhum")
    fila = sorted(db.clipes("agendado"), key=lambda c: c["agendado_para"])
    if fila:
        print("\npróximos Reels:")
        for c in fila:
            quando = datetime.fromisoformat(c["agendado_para"])
            print(f"  {quando:%d/%m %H:%M}  nota {c['nota']:>3}  {c['titulo']}")
    publicados = sorted(db.clipes("publicado"), key=lambda c: c["publicado_em"] or "", reverse=True)
    if publicados:
        print(f"\npublicados ({len(publicados)}), mais recentes:")
        for c in publicados[:5]:
            print(f"  {c['titulo'][:50]:<50}  {c['link'] or ''}")
    erros = [c for c in db.clipes() if c["erro"] and c["status"] != "publicado"][:5]
    if erros:
        print("\núltimos erros:")
        for c in erros:
            print(f"  {c['titulo'][:40]}: {c['erro'][:120]}")
    print()


def cmd_conta(cfg, _):
    from .instagram import Instagram
    ig = Instagram(cfg, banco())
    me = ig.conta()
    usados, total = ig.cota()
    print(f"\nO token é da conta @{me.get('username')} ({me.get('account_type', '?')}), "
          f"id {ig.ig_id}")
    print(f"posts publicados pela API nas últimas 24 h: {usados}" + (f" de {total}" if total else ""))
    print()


def cmd_testar(cfg, _):
    ok = True

    def item(nome, passou, detalhe=""):
        nonlocal ok
        ok &= bool(passou)
        print(f"  {'ok ' if passou else 'FALHOU'}  {nome}" + (f" — {detalhe}" if detalhe else ""))

    print("\nFerramentas")
    try:
        item("skill stream-clips", True, str(pasta_skill(cfg)))
    except Exception as exc:  # noqa: BLE001
        item("skill stream-clips", False, str(exc))
    item("ambiente da skill (setup)", (Path.home() / ".streamclips" / "venv").exists(),
         "rode: python3 ~/.claude/skills/stream-clips/scripts/streamclips.py setup")
    for prog in ("ffmpeg", "claude"):
        item(prog, shutil.which(prog), "" if shutil.which(prog) else "não está no PATH")
    try:
        garantir_modelo_rosto()
        item("modelo de rosto", MODELO_ROSTO.exists())
    except Exception as exc:  # noqa: BLE001
        item("modelo de rosto", False, str(exc))

    print("\nStreamers")
    liberados = cfg.streamers_liberados
    item("pelo menos 1 streamer com permissao = true", liberados,
         ", ".join(s.nome for s in liberados) or "edite [[streamers]] no config.toml")
    for s in liberados:
        lives = descobrir.lives_recentes(s, cfg)
        item(f"{s.nome}: lives recentes de {cfg['canal'].get('assunto')}", True,
             f"{len(lives)} achada(s)" + (f": {lives[0]['titulo'][:50]!r}" if lives else ""))

    print("\nInstagram (API oficial da Meta)")
    try:
        from .instagram import Instagram
        ig = Instagram(cfg, banco())
        me = ig.conferir_conta()
        item("token e conta da página de cortes", True,
             f"@{me.get('username')} ({me.get('account_type', '?')})")
        usados, total = ig.cota()
        item("cota de publicação", not total or usados < total,
             f"{usados} de {total or '?'} nas últimas 24 h")
    except Exception as exc:  # noqa: BLE001
        item("token e conta da página de cortes", False, str(exc))

    print("\n" + ("TUDO PRONTO." if ok else "Corrija o que FALHOU e rode de novo.") + "\n")
    return 0 if ok else 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m fabrica", description="Fábrica de Cortes GTA 6")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("rodar", help="uma rodada: publicar o que venceu, buscar lives e cortar")
    r.add_argument("--simular", action="store_true", help="corta, mas só mostra o que publicaria")
    r.add_argument("--so-cortar", action="store_true")
    r.add_argument("--so-postar", action="store_true")
    r.add_argument("--automatico", action="store_true",
                   help="(agendador) só busca lives se já passou o intervalo de busca")
    sub.add_parser("status")
    sub.add_parser("testar")
    sub.add_parser("conta", help="de qual Instagram é o token + cota de posts")
    sub.add_parser("pausar")
    sub.add_parser("retomar")
    a = sub.add_parser("instalar-agendador")
    a.add_argument("--a-cada", type=int, default=10, help="minutos entre rodadas (padrão 10)")
    sub.add_parser("remover-agendador")
    opts = p.parse_args(argv)

    from .instagram import ErroInstagram
    try:
        cfg = carregar()
        if opts.cmd == "rodar":
            rodar(cfg, opts.simular, opts.so_cortar, opts.so_postar, opts.automatico)
        elif opts.cmd == "status":
            cmd_status(cfg, opts)
        elif opts.cmd == "testar":
            return cmd_testar(cfg, opts)
        elif opts.cmd == "conta":
            cmd_conta(cfg, opts)
        elif opts.cmd == "pausar":
            banco().set("pausado", True)
            log("fábrica PAUSADA: nada novo será cortado nem publicado", "aviso")
        elif opts.cmd == "retomar":
            banco().set("pausado", False)
            log("fábrica retomada", "ok")
        elif opts.cmd == "instalar-agendador":
            caminho = agendador.instalar(opts.a_cada)
            log(f"agendador instalado: roda a cada {opts.a_cada} min ({caminho})", "ok")
        elif opts.cmd == "remover-agendador":
            agendador.remover()
            log("agendador removido", "ok")
    except (ErroConfig, ErroInstagram, RuntimeError) as exc:
        log(str(exc), "erro")
        return 1
    return 0


if __name__ == "__main__":
    DADOS.mkdir(parents=True, exist_ok=True)
    sys.exit(main())
