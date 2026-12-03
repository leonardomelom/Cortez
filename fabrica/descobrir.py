"""Acha as lives recentes de GTA 6 dos streamers liberados (permissao = true).

Usa o yt-dlp que a skill instalou (~/.streamclips/venv/bin/yt-dlp). Sem chave de API."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

from .config import Config, Streamer
from .log import log

YT_DLP_SKILL = Path.home() / ".streamclips" / "venv" / "bin" / "yt-dlp"


def yt_dlp() -> str:
    if YT_DLP_SKILL.exists():
        return str(YT_DLP_SKILL)
    achado = shutil.which("yt-dlp")
    if not achado:
        raise RuntimeError("yt-dlp não encontrado. Rode o setup da skill stream-clips primeiro.")
    return achado


def pagina_de_lives(s: Streamer) -> str:
    if s.plataforma == "twitch":
        return f"https://www.twitch.tv/{s.canal}/videos?filter=archives&sort=time"
    if s.plataforma == "kick":
        return f"https://kick.com/{s.canal}/videos"
    handle = s.canal if s.canal.startswith("@") else "@" + s.canal
    return f"https://www.youtube.com/{handle}/streams"


def _args(cfg: Config):
    args = ["--no-warnings"]
    cookies = cfg["skill"].get("cookies")
    if cookies:
        args += ["--cookies-from-browser", cookies]
    return args


def _json(cmd, timeout=180):
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        detalhe = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["?"]
        raise RuntimeError(detalhe[0][:300])
    return json.loads(proc.stdout)


def bate_titulo(titulo: str, palavras) -> bool:
    t = (titulo or "").lower()
    return any(p.lower() in t for p in palavras)


def lives_recentes(s: Streamer, cfg: Config):
    """Lives do streamer que batem com o assunto, mais novas primeiro, dentro da idade máxima."""
    palavras = cfg["canal"].get("palavras_chave", [])
    max_idade = float(cfg["cortes"].get("max_idade_horas", 48)) * 3600
    quantas = int(cfg["cortes"].get("lives_por_streamer", 1))
    exe, args = yt_dlp(), _args(cfg)
    pagina = pagina_de_lives(s)
    try:
        lista = _json([exe, "--flat-playlist", "--playlist-end", "6", "-J", *args, pagina])
    except (RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        log(f"{s.nome}: não consegui ler {pagina} ({exc})", "aviso")
        return []
    achadas = []
    for e in lista.get("entries") or []:
        titulo = e.get("title") or ""
        if not s.todas_as_lives and not bate_titulo(titulo, palavras):
            continue
        url = e.get("url") or e.get("webpage_url") or ""
        if not url.startswith("http"):
            url = f"https://www.youtube.com/watch?v={e.get('id')}"
        try:
            info = _json([exe, "-J", "--no-playlist", *args, url])
        except (RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            log(f"{s.nome}: pulei {url} ({exc})", "aviso")
            continue
        inicio = info.get("timestamp") or info.get("release_timestamp") or 0
        if inicio and time.time() - inicio > max_idade:
            break  # a lista vem da mais nova para a mais velha
        achadas.append({
            "url": url, "streamer": s.nome, "titulo": titulo,
            "duracao": float(info.get("duration") or e.get("duration") or 0),
            "ao_vivo": info.get("live_status") == "is_live" or bool(info.get("is_live")),
            "inicio_ts": float(inicio or time.time()),
        })
        if len(achadas) >= quantas:
            break
    return achadas


MAX_TENTATIVAS = 3
MIN_NOVO = 30 * 60  # só volta numa live quando ela cresceu pelo menos 30 min


def _campo(registro, chave, padrao=0):
    try:
        valor = registro[chave]
    except (KeyError, IndexError):
        return padrao
    return padrao if valor is None else valor


def o_que_fazer(live: dict, registro) -> str | None:
    """'tudo' (live nova), 'novo' (só o trecho novo de uma live que cresceu) ou None."""
    if registro is None:
        return "tudo"
    feito = float(_campo(registro, "processada_ate"))
    if _campo(registro, "status", "") in ("erro", "cortando"):  # "cortando" = caiu no meio
        visto = float(_campo(registro, "duracao"))
        if (int(_campo(registro, "tentativas")) >= MAX_TENTATIVAS
                and live["duracao"] - visto < MIN_NOVO):
            return None  # desistiu desta live até ela crescer de novo
        return "novo" if feito else "tudo"
    return "novo" if live["duracao"] - feito >= MIN_NOVO else None
