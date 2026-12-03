"""Escolhe o horário de cada Reel: janelas fixas ou o quanto antes, sem lotar o dia."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from .config import Config


def _hm(texto: str) -> time:
    h, m = texto.strip().split(":")
    return time(int(h), int(m))


def _livre(c: datetime, ocupados, por_dia: int, intervalo: timedelta) -> bool:
    mesmo_dia = sum(1 for o in ocupados if o.astimezone(c.tzinfo).date() == c.date())
    if mesmo_dia >= por_dia:
        return False
    return all(abs(c - o) >= intervalo for o in ocupados)


def proximo_horario(ocupados, cfg: Config, agora: datetime | None = None,
                    dias: int = 7) -> datetime | None:
    p = cfg["postagem"]
    tz = ZoneInfo(p.get("fuso", "America/Sao_Paulo"))
    agora = (agora or datetime.now(tz)).astimezone(tz)
    inicio = agora + timedelta(minutes=int(p.get("antecedencia_minutos", 15)))
    por_dia = int(p.get("maximo_por_dia", 6))
    intervalo = timedelta(minutes=int(p.get("intervalo_minimo_minutos", 90)))
    ocupados = [o.astimezone(tz) for o in ocupados]

    if p.get("modo", "janelas") == "janelas":
        janelas = sorted(_hm(j) for j in p.get("janelas", []))
        for d in range(dias + 1):
            dia = (inicio + timedelta(days=d)).date()
            for j in janelas:
                c = datetime.combine(dia, j, tz)
                if c >= inicio and _livre(c, ocupados, por_dia, intervalo):
                    return c
        return None

    # modo "asap": o quanto antes, dentro do horário ativo
    abre, fecha = (_hm(x) for x in p.get("horario_ativo", ["09:00", "23:59"]))
    c = inicio.replace(second=0, microsecond=0)
    limite = inicio + timedelta(days=dias)
    while c <= limite:
        if c.time() < abre:
            c = datetime.combine(c.date(), abre, tz)
        elif c.time() > fecha:
            c = datetime.combine(c.date() + timedelta(days=1), abre, tz)
            continue
        if _livre(c, ocupados, por_dia, intervalo):
            return c
        proximos = [o + intervalo for o in ocupados if o + intervalo > c]
        c = min(proximos) if proximos else c + timedelta(minutes=15)
        mesmo_dia = sum(1 for o in ocupados if o.date() == c.date())
        if mesmo_dia >= por_dia:
            c = datetime.combine(c.date() + timedelta(days=1), abre, tz)
    return None
