"""Carrega config.toml + .env e valida o que cada etapa precisa."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - Python 3.9/3.10
    import tomli as tomllib

RAIZ = Path(__file__).resolve().parent.parent
DADOS = Path(os.environ.get("FABRICA_DADOS", RAIZ / "dados"))


class ErroConfig(RuntimeError):
    """Problema de configuração que o usuário precisa corrigir."""


@dataclass
class Streamer:
    nome: str
    plataforma: str
    canal: str
    instagram: str = ""
    permissao: bool = False
    regras: str = ""
    todas_as_lives: bool = False
    cam: str = ""   # "x,y,w,h" em frações da tela: posição fixa da facecam deste streamer

    @property
    def link(self) -> str:
        if self.plataforma == "twitch":
            return f"twitch.tv/{self.canal}"
        if self.plataforma == "kick":
            return f"kick.com/{self.canal}"
        handle = self.canal if self.canal.startswith("@") else "@" + self.canal
        return f"youtube.com/{handle}"


@dataclass
class Config:
    bruto: dict
    streamers: list = field(default_factory=list)

    def __getitem__(self, secao):
        return self.bruto.get(secao, {})

    @property
    def streamers_liberados(self):
        return [s for s in self.streamers if s.permissao]


def carregar_env(caminho: Path):
    """Lê um .env simples (CHAVE=valor) sem sobrescrever o ambiente."""
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        valor = valor.strip().strip('"').strip("'")
        os.environ.setdefault(chave.strip(), valor)


def carregar(caminho: Path | None = None) -> Config:
    caminho = caminho or RAIZ / "config.toml"
    if not caminho.exists():
        raise ErroConfig(f"{caminho} não existe. Rode ./setup.sh ou copie config.example.toml.")
    carregar_env(RAIZ / ".env")
    with open(caminho, "rb") as fh:
        bruto = tomllib.load(fh)
    streamers = []
    for item in bruto.get("streamers", []):
        s = Streamer(**{k: v for k, v in item.items() if k in Streamer.__dataclass_fields__})
        s.plataforma = s.plataforma.lower().strip()
        if s.plataforma not in ("twitch", "youtube", "kick"):
            raise ErroConfig(f"streamer {s.nome}: plataforma '{s.plataforma}' inválida")
        streamers.append(s)
    return Config(bruto=bruto, streamers=streamers)


def exigir(cfg: Config, secao: str, *chaves: str):
    faltando = [c for c in chaves if not str(cfg[secao].get(c, "")).strip()]
    if faltando:
        raise ErroConfig(f"config.toml [{secao}]: preencha {', '.join(faltando)}")


def segredo(nome: str) -> str:
    valor = os.environ.get(nome, "").strip()
    if not valor:
        raise ErroConfig(f"falta {nome} no .env")
    return valor
