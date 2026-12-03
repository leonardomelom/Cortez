"""Chama a skill stream-clips para uma live e devolve os clipes que ela fez."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from .config import DADOS, Config, Streamer
from .log import log

STREAMCLIPS_HOME = Path(os.environ.get("STREAMCLIPS_HOME", Path.home() / "StreamClips"))
MODELO_ROSTO = Path.home() / ".streamclips" / "models" / "face_yunet.onnx"
ESPELHO_ROSTO = ("https://huggingface.co/opencv/face_detection_yunet/resolve/main/"
                 "face_detection_yunet_2023mar.onnx")


class ErroCorte(RuntimeError):
    pass


class SemMomentos(ErroCorte):
    """A live foi analisada, mas não tem nada forte (não é erro: não tenta de novo)."""


# mensagens da skill que significam "analisei e não tem o que cortar"
SINAIS_SEM_MOMENTOS = ("nothing strong enough", "not enough talking", "no speech was found",
                       "nothing new to clip")


def cache_da_skill(url: str) -> list:
    """Pastas de trabalho da skill para esta URL (~/StreamClips/.cache/<slug>_<sha1[:10]>)."""
    chave = hashlib.sha1(url.strip().encode()).hexdigest()[:10]
    return list((STREAMCLIPS_HOME / ".cache").glob(f"*_{chave}"))


def apagar_audio_velho(url: str):
    """A skill reaproveita o áudio baixado de uma tentativa anterior. Se a live cresceu desde
    então, esse áudio está curto demais e o trecho novo nunca seria cortado."""
    for pasta in cache_da_skill(url):
        for audio in pasta.glob("audio.*"):
            audio.unlink(missing_ok=True)


def pasta_skill(cfg: Config) -> Path:
    pasta = Path(cfg["skill"].get("pasta", "~/.claude/skills/stream-clips")).expanduser()
    if not (pasta / "scripts" / "streamclips.py").exists():
        raise ErroCorte(f"skill stream-clips não encontrada em {pasta}")
    return pasta


def garantir_modelo_rosto():
    """Sem o modelo YuNet a skill cai num detector que não existe no OpenCV 5 e TODO
    clipe falha. Baixa de um espelho se o download do setup não deu certo."""
    if MODELO_ROSTO.exists() and MODELO_ROSTO.stat().st_size > 10_000:
        return
    import urllib.request
    MODELO_ROSTO.parent.mkdir(parents=True, exist_ok=True)
    log("baixando o modelo de rosto (YuNet) do espelho HuggingFace...", "passo")
    urllib.request.urlretrieve(ESPELHO_ROSTO, MODELO_ROSTO)
    if MODELO_ROSTO.stat().st_size < 10_000:
        MODELO_ROSTO.unlink(missing_ok=True)
        raise ErroCorte("não consegui baixar o modelo de rosto da skill")


def ajustar_settings_skill(cfg: Config):
    """Grava em ~/StreamClips/settings.json o que a fábrica precisa (mantém o resto)."""
    caminho = STREAMCLIPS_HOME / "settings.json"
    atual = {}
    if caminho.exists():
        try:
            atual = json.loads(caminho.read_text(encoding="utf-8")) or {}
        except ValueError:
            atual = {}
    desejado = dict(atual)
    desejado["scan_model"] = cfg["skill"].get("modelo_transcricao", "base")
    if desejado != atual:
        STREAMCLIPS_HOME.mkdir(parents=True, exist_ok=True)
        caminho.write_text(json.dumps(desejado, indent=2), encoding="utf-8")


def quantos_cortes(segundos: float, cfg: Config) -> int:
    c = cfg["cortes"]
    n = round(segundos / 3600 * float(c.get("cortes_por_hora", 0.75)))
    return int(min(max(n, int(c.get("minimo_por_live", 3))), int(c.get("maximo_por_live", 8))))


def foco(s: Streamer, cfg: Config) -> str:
    assunto = cfg["canal"].get("assunto", "GTA 6")
    extra = cfg["canal"].get("foco", "")
    return (f"Streamer: {s.nome} ({s.link}). Público: brasileiros no Instagram Reels. "
            f"Escreva title, caption e hashtags em português do Brasil (pt-BR), com linguagem "
            f"natural de gamer BR. O title deve citar {s.nome} e {assunto}. "
            f"A caption é só o gancho (1 frase + pergunta), sem crédito nem hashtags."
            + (f" Prefira: {extra}." if extra else ""))


def comando(url: str, s: Streamer, cfg: Config, n: int, so_novo: bool) -> list:
    sk, ct, cn = cfg["skill"], cfg["cortes"], cfg["canal"]
    # qualquer python3 serve: o streamclips.py se reexecuta no ambiente da skill
    cmd = [sys.executable, str(pasta_skill(cfg) / "scripts" / "streamclips.py"), "clip", url,
           "--topic", cn.get("assunto", "GTA 6"), "--clips", str(n),
           "--brain", sk.get("brain", "claude"), "--language", cn.get("idioma", "pt"),
           "--min", str(ct.get("duracao_min", 15)), "--max", str(ct.get("duracao_max", 59)),
           "--focus", foco(s, cfg), "--parallel", "1"]
    if sk.get("modelo"):
        cmd += ["--model", sk["modelo"]]
    if sk.get("cookies"):
        cmd += ["--cookies", sk["cookies"]]
    if s.cam:
        cmd += ["--cam", s.cam]
    if sk.get("rapido", True):
        cmd.append("--fast")
    if so_novo:
        cmd.append("--new-only")
    return cmd


def id_clipe(url: str, inicio: float, fim: float) -> str:
    return hashlib.sha1(f"{url}|{inicio:.1f}|{fim:.1f}".encode()).hexdigest()[:12]


def cortar(live: dict, s: Streamer, cfg: Config, so_novo: bool = False,
           audio_velho: bool = False) -> list:
    """Roda a skill e devolve [{id, arquivo, titulo, legenda, hashtags, nota, ...}]."""
    garantir_modelo_rosto()
    ajustar_settings_skill(cfg)
    if audio_velho:
        apagar_audio_velho(live["url"])
    restante = live["duracao"] if not so_novo else max(0.0, live["duracao"] - live.get("feito", 0))
    n = quantos_cortes(restante or 3600, cfg)
    cmd = comando(live["url"], s, cfg, n, so_novo)
    log(f"{s.nome}: cortando {live['titulo'][:60]!r} ({n} cortes"
        + (", só o trecho novo" if so_novo else "") + ")", "passo")

    (DADOS / "logs").mkdir(parents=True, exist_ok=True)
    log_skill = DADOS / "logs" / f"skill-{datetime.now():%Y%m%d-%H%M%S}.log"
    with open(log_skill, "w", encoding="utf-8") as fh:  # escrito ao vivo: dá para tail -f
        try:
            proc = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, timeout=4 * 3600)
        except subprocess.TimeoutExpired:
            raise ErroCorte(f"a skill passou de 4 h nesta live. Log: {log_skill}") from None
    saida = log_skill.read_text(encoding="utf-8", errors="replace")
    if proc.returncode == 3:
        raise ErroCorte("a skill entrou em modo agente (o `claude -p` falhou?). Veja " + str(log_skill))
    pastas = re.findall(r"^\s+folder: (.+)$", saida, re.M)
    if proc.returncode != 0 or not pastas:
        if any(sinal in saida for sinal in SINAIS_SEM_MOMENTOS):
            raise SemMomentos("a IA não achou momento forte o bastante nesta live")
        ultimas = " | ".join(saida.strip().splitlines()[-3:])[:400]
        raise ErroCorte(f"a skill falhou ({ultimas}). Log: {log_skill}")
    feitos_agora = re.findall(r"-> (\d+) clip\(s\)", saida)
    if feitos_agora and feitos_agora[-1] == "0":
        # a skill sai com código 0 mesmo quando todos os clipes falham ao renderizar
        raise ErroCorte(f"nenhum clipe renderizou (veja os 'clip N failed'). Log: {log_skill}")
    pasta = Path(pastas[-1].strip())
    dados = json.loads((pasta / "clips.json").read_text(encoding="utf-8")) \
        if (pasta / "clips.json").exists() else {"clips": []}

    destino = DADOS / "clipes"
    destino.mkdir(parents=True, exist_ok=True)
    feitos = []
    for c in dados.get("clips", []):
        origem = pasta / c["file"]
        if not origem.exists():
            continue
        cid = id_clipe(live["url"], c["start"], c["end"])
        mp4 = destino / f"{cid}.mp4"
        if not mp4.exists():
            shutil.copy2(origem, mp4)
        check = pasta / "checks" / (Path(c["file"]).stem + ".jpg")
        if check.exists():
            shutil.copy2(check, destino / f"{cid}.jpg")
        feitos.append({
            "id": cid, "arquivo": str(mp4), "titulo": c.get("title") or "",
            "legenda": c.get("caption") or "", "hashtags": c.get("hashtags") or [],
            "nota": int(c.get("score") or 0), "porque": c.get("why") or "",
            "inicio": c["start"], "fim": c["end"], "segundos": c.get("seconds") or 0,
        })
    if not feitos:
        raise ErroCorte(f"a skill terminou sem nenhum clipe. Log: {log_skill}")
    return feitos
