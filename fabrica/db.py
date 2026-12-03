"""Estado em SQLite: lives já processadas e a fila de clipes."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS lives (
    url TEXT PRIMARY KEY,
    streamer TEXT NOT NULL,
    titulo TEXT,
    duracao REAL,
    ao_vivo INTEGER DEFAULT 0,
    inicio_ts REAL,
    processada_ate REAL DEFAULT 0,
    status TEXT DEFAULT 'nova',
    erro TEXT,
    tentativas INTEGER DEFAULT 0,
    atualizado TEXT
);
CREATE TABLE IF NOT EXISTS clipes (
    id TEXT PRIMARY KEY,
    live_url TEXT NOT NULL,
    streamer TEXT NOT NULL,
    arquivo TEXT NOT NULL,
    titulo TEXT,
    legenda TEXT,
    hashtags TEXT,
    nota INTEGER,
    porque TEXT,
    inicio REAL,
    fim REAL,
    segundos REAL,
    live_inicio_ts REAL,
    criado TEXT,
    status TEXT DEFAULT 'pronto',
    agendado_para TEXT,
    container_id TEXT,
    post_id TEXT,
    link TEXT,
    publicado_em TEXT,
    erro TEXT,
    atualizado TEXT
);
CREATE TABLE IF NOT EXISTS estado (chave TEXT PRIMARY KEY, valor TEXT);
"""

# status de clipe: pronto -> agendado (horário reservado) -> publicado
#                  abaixo_da_nota | expirado | bloqueado | erro


def agora_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Banco:
    def __init__(self, caminho: Path):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        # timeout: corte e postagem podem rodar ao mesmo tempo em processos diferentes
        self.con = sqlite3.connect(str(caminho), timeout=30)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(ESQUEMA)
        self.con.commit()

    # ---- estado geral -----------------------------------------------------
    def get(self, chave, padrao=None):
        row = self.con.execute("SELECT valor FROM estado WHERE chave=?", (chave,)).fetchone()
        return json.loads(row["valor"]) if row else padrao

    def set(self, chave, valor):
        self.con.execute("INSERT OR REPLACE INTO estado VALUES (?, ?)", (chave, json.dumps(valor)))
        self.con.commit()

    @property
    def pausado(self):
        return bool(self.get("pausado", False))

    # ---- lives ------------------------------------------------------------
    def live(self, url):
        return self.con.execute("SELECT * FROM lives WHERE url=?", (url,)).fetchone()

    def salvar_live(self, url, **campos):
        campos["atualizado"] = agora_iso()
        if self.live(url):
            sets = ", ".join(f"{k}=?" for k in campos)
            self.con.execute(f"UPDATE lives SET {sets} WHERE url=?", (*campos.values(), url))
        else:
            campos["url"] = url
            cols = ", ".join(campos)
            marks = ", ".join("?" for _ in campos)
            self.con.execute(f"INSERT INTO lives ({cols}) VALUES ({marks})", tuple(campos.values()))
        self.con.commit()

    # ---- clipes -----------------------------------------------------------
    def clipe(self, cid):
        return self.con.execute("SELECT * FROM clipes WHERE id=?", (cid,)).fetchone()

    def inserir_clipe(self, **campos):
        if self.clipe(campos["id"]):
            return False
        campos.setdefault("criado", agora_iso())
        campos["atualizado"] = agora_iso()
        if isinstance(campos.get("hashtags"), list):
            campos["hashtags"] = json.dumps(campos["hashtags"], ensure_ascii=False)
        cols = ", ".join(campos)
        marks = ", ".join("?" for _ in campos)
        self.con.execute(f"INSERT INTO clipes ({cols}) VALUES ({marks})", tuple(campos.values()))
        self.con.commit()
        return True

    def atualizar_clipe(self, cid, **campos):
        campos["atualizado"] = agora_iso()
        sets = ", ".join(f"{k}=?" for k in campos)
        self.con.execute(f"UPDATE clipes SET {sets} WHERE id=?", (*campos.values(), cid))
        self.con.commit()

    def clipes(self, *status):
        if status:
            marks = ", ".join("?" for _ in status)
            q = f"SELECT * FROM clipes WHERE status IN ({marks}) ORDER BY nota DESC, criado"
            return self.con.execute(q, status).fetchall()
        return self.con.execute("SELECT * FROM clipes ORDER BY criado DESC").fetchall()

    def horarios_ocupados(self):
        """Horários já reservados ou usados (contam para o limite do dia e o intervalo)."""
        rows = self.con.execute(
            "SELECT agendado_para FROM clipes WHERE agendado_para IS NOT NULL "
            "AND status IN ('agendado', 'publicado')").fetchall()
        return [r["agendado_para"] for r in rows]

    def contagem(self):
        rows = self.con.execute("SELECT status, COUNT(*) n FROM clipes GROUP BY status").fetchall()
        return {r["status"]: r["n"] for r in rows}
