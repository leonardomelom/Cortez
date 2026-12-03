"""Instala/remove o agendamento no macOS (launchd): roda a fábrica a cada N minutos.
A cada rodada ela publica o Reel cuja hora chegou; a busca de lives só acontece a cada
[cortes] buscar_a_cada_minutos."""

from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from .config import DADOS, RAIZ

ROTULO = "br.fabricacortes.gta6"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{ROTULO}.plist"


def _path() -> str:
    pastas = [str(Path(sys.executable).parent), "/opt/homebrew/bin", "/usr/local/bin",
              str(Path.home() / ".local" / "bin"), str(Path.home() / ".claude" / "local"),
              "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    for prog in ("claude", "ffmpeg", "deno", "node"):  # onde estão hoje no seu terminal
        achado = shutil.which(prog)
        if achado:
            pastas.insert(1, str(Path(achado).parent))
    vistos = []
    for p in pastas:
        if p not in vistos:
            vistos.append(p)
    return ":".join(vistos)


def instalar(a_cada_min: int = 10) -> Path:
    if sys.platform != "darwin":
        raise RuntimeError("o agendador automático é para macOS (launchd)")
    if not shutil.which("claude"):
        raise RuntimeError("o comando `claude` não está no PATH deste terminal. "
                           "Abra o Claude Code uma vez e rode de novo.")
    (DADOS / "logs").mkdir(parents=True, exist_ok=True)
    plist = {
        "Label": ROTULO,
        "ProgramArguments": [sys.executable, "-m", "fabrica", "rodar", "--automatico"],
        "WorkingDirectory": str(RAIZ),
        "StartInterval": int(a_cada_min) * 60,
        "RunAtLoad": True,
        "StandardOutPath": str(DADOS / "logs" / "launchd.out.log"),
        "StandardErrorPath": str(DADOS / "logs" / "launchd.err.log"),
        "EnvironmentVariables": {"PATH": _path(), "LANG": "pt_BR.UTF-8",
                                 "PYTHONUNBUFFERED": "1"},
        "ProcessType": "Background",
        "LowPriorityIO": True,
    }
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    remover(silencioso=True)
    with open(PLIST, "wb") as fh:
        plistlib.dump(plist, fh)
    dominio = f"gui/{os.getuid()}"
    proc = subprocess.run(["launchctl", "bootstrap", dominio, str(PLIST)],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"launchctl recusou: {proc.stderr.strip()}")
    return PLIST


def remover(silencioso: bool = False):
    if PLIST.exists():
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{ROTULO}"],
                       capture_output=True)
        PLIST.unlink(missing_ok=True)
    elif not silencioso:
        print("agendador não estava instalado")
