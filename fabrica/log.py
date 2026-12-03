"""Log no terminal + arquivo, e notificação do macOS."""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime

from .config import DADOS

ICONES = {"info": " ", "passo": ">", "ok": "+", "aviso": "!", "erro": "x"}


def log(msg: str, tipo: str = "info"):
    linha = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {ICONES.get(tipo, ' ')} {msg}"
    print(linha, flush=True)
    try:
        (DADOS / "logs").mkdir(parents=True, exist_ok=True)
        with open(DADOS / "logs" / f"{datetime.now():%Y-%m}.log", "a", encoding="utf-8") as fh:
            fh.write(linha + "\n")
    except OSError:
        pass


def notificar(titulo: str, texto: str, ativo: bool = True):
    if not ativo or sys.platform != "darwin":
        return
    seguro = lambda s: s.replace("\\", "").replace('"', "'")[:180]  # noqa: E731
    script = f'display notification "{seguro(texto)}" with title "{seguro(titulo)}"'
    subprocess.run(["osascript", "-e", script], capture_output=True)
