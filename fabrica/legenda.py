"""Texto do post: gancho da IA + crédito do streamer + hashtags."""

from __future__ import annotations

import re

from .config import Config, Streamer

LIMITE_INSTAGRAM = 2200


def _tag(t: str) -> str:
    t = re.sub(r"[^\w]", "", str(t).strip().lstrip("#"), flags=re.UNICODE)
    return f"#{t.lower()}" if t else ""


def hashtags(da_ia, s: Streamer, cfg: Config):
    fixas = cfg["canal"].get("hashtags_fixas", [])
    limite = int(cfg["canal"].get("max_hashtags", 5))
    vistas, saida = set(), []
    for t in [*fixas, s.nome, *(da_ia or [])]:
        tag = _tag(t)
        if tag and tag not in vistas:
            vistas.add(tag)
            saida.append(tag)
    return saida[:limite]


def credito(s: Streamer) -> str:
    quem = s.nome + (f" ({s.instagram})" if s.instagram else "")
    return f"🎥 Créditos: {quem} | ao vivo em {s.link}"


def montar(gancho: str, tags_ia, s: Streamer, cfg: Config) -> str:
    gancho = (gancho or "").strip()
    # a IA às vezes já coloca hashtags no gancho: tira para não duplicar
    gancho = re.sub(r"\s*#\w+", "", gancho).strip()
    partes = [p for p in (gancho, credito(s), " ".join(hashtags(tags_ia, s, cfg))) if p]
    texto = "\n\n".join(partes)
    if len(texto) > LIMITE_INSTAGRAM:  # nunca corta o crédito
        sobra = LIMITE_INSTAGRAM - len(texto) + len(gancho) - 1
        texto = texto.replace(gancho, gancho[:max(0, sobra)].rstrip() + "…", 1)
    return texto
