"""Publica Reels direto na API oficial do Instagram (Meta), de graça.

Usa a "Instagram API with Instagram Login" (graph.instagram.com), para contas Profissionais
(Criador ou Empresa). O vídeo sobe direto deste Mac (upload resumable), sem bucket público.

Fluxo de um Reel:
  1. POST /{ig_id}/media  (media_type=REELS, upload_type=resumable) -> container + uri
  2. POST {uri}           (os bytes do .mp4)
  3. GET  /{container}    até status_code = FINISHED
  4. POST /{ig_id}/media_publish (creation_id) -> id do post
A API não agenda: quem decide a hora é a fábrica (ela roda a cada 10 min)."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .config import Config, ErroConfig

GRAPH = "https://graph.instagram.com"
TOKEN_EXPIRADO = 190


class ErroInstagram(RuntimeError):
    def __init__(self, msg: str, temporario: bool = False, codigo=None):
        super().__init__(msg)
        self.temporario = temporario   # vale tentar de novo na próxima rodada
        self.codigo = codigo


class ContaErrada(ErroInstagram):
    """O token não é da página de cortes: nada deve ser publicado."""


def _hash(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()[:16]


class Instagram:
    ESPERA = 10          # segundos entre as consultas de processamento do vídeo
    LIMITE_ESPERA = 600  # desiste de esperar depois disso (tenta de novo na próxima rodada)

    def __init__(self, cfg: Config, db=None):
        i = cfg["instagram"]
        self.cfg = cfg
        self.db = db
        self.base = str(i.get("url_base") or GRAPH).rstrip("/")
        self.versao = i.get("versao_api", "v24.0")
        self.esperada = str(i.get("conta_esperada", "")).strip().lstrip("@").lower()
        self.do_env = os.environ.get("INSTAGRAM_TOKEN", "").strip()
        if not self.do_env:
            raise ErroConfig("falta INSTAGRAM_TOKEN no .env (veja o README: 'Instagram')")
        self.token = self.do_env
        if db is not None:
            salvo = db.get("instagram_token") or {}
            if salvo.get("origem") == _hash(self.do_env) and salvo.get("token"):
                self.token = salvo["token"]  # versão renovada do mesmo token
        self._me = None

    # ---- HTTP ----------------------------------------------------------------
    def _req(self, metodo, caminho=None, params=None, form=None, url=None, corpo=None,
             headers=None, timeout=60):
        url = url or f"{self.base}/{self.versao}/{caminho.lstrip('/')}"
        q = dict(params or {})
        if corpo is None:
            q["access_token"] = self.token
        if q:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(q)
        dados = corpo if corpo is not None else (
            urllib.parse.urlencode(form).encode() if form is not None else None)
        req = urllib.request.Request(url, data=dados, method=metodo, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                texto = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            bruto = exc.read().decode("utf-8", "replace")
            try:
                err = json.loads(bruto).get("error", {})
            except ValueError:
                err = {}
            codigo = err.get("code")
            msg = err.get("error_user_msg") or err.get("message") or bruto[:300]
            if codigo == TOKEN_EXPIRADO:
                raise ErroInstagram("o token do Instagram expirou ou é inválido: gere outro no "
                                    "painel da Meta e cole em INSTAGRAM_TOKEN no .env",
                                    codigo=codigo) from None
            temporario = bool(err.get("is_transient")) or exc.code >= 500 or codigo in (1, 2, 4, 17, 341)
            raise ErroInstagram(f"Instagram {exc.code}: {msg}", temporario, codigo) from None
        except urllib.error.URLError as exc:
            raise ErroInstagram(f"sem conexão com o Instagram ({exc.reason})", temporario=True) from None
        except (socket.timeout, TimeoutError):
            raise ErroInstagram("o Instagram não respondeu a tempo", temporario=True) from None
        try:
            return json.loads(texto) if texto.strip() else {}
        except ValueError:
            return {"texto": texto}

    # ---- conta -----------------------------------------------------------------
    def conta(self) -> dict:
        if self._me is None:
            self._me = self._req("GET", "me", {"fields": "user_id,username,account_type"})
        return self._me

    @property
    def ig_id(self) -> str:
        me = self.conta()
        return str(me.get("user_id") or me.get("id"))

    def conferir_conta(self) -> dict:
        if not self.esperada:
            raise ContaErrada("preencha [instagram] conta_esperada no config.toml (o @ da página de cortes)")
        me = self.conta()
        usuario = str(me.get("username", "")).lower()
        if usuario != self.esperada:
            raise ContaErrada(f"o token é da conta @{usuario}, não de @{self.esperada}. Gere o "
                              f"token logado na página de cortes.")
        return me

    def cota(self):
        """(posts publicados pela API nas últimas 24 h, limite)."""
        r = self._req("GET", f"{self.ig_id}/content_publishing_limit", {"fields": "quota_usage,config"})
        d = (r.get("data") or [{}])[0]
        return int(d.get("quota_usage") or 0), int((d.get("config") or {}).get("quota_total") or 0)

    def renovar_token(self):
        """Tokens longos duram 60 dias; renova uma vez por semana (no máximo 1 tentativa/dia)."""
        if self.db is None:
            return
        agora = time.time()
        st = self.db.get("instagram_token") or {}
        if st.get("origem") != _hash(self.do_env):   # token novo colado no .env
            st = {"origem": _hash(self.do_env), "token": self.do_env, "renovado_em": 0, "tentativa_em": 0}
        if agora - st.get("renovado_em", 0) < 7 * 86400 or agora - st.get("tentativa_em", 0) < 86400:
            return
        st["tentativa_em"] = agora
        try:
            r = self._req("GET", url=f"{self.base}/refresh_access_token",
                          params={"grant_type": "ig_refresh_token"})
            if r.get("access_token"):
                st.update(token=r["access_token"], renovado_em=agora)
                self.token = r["access_token"]
        finally:
            self.db.set("instagram_token", st)

    # ---- publicação --------------------------------------------------------------
    def criar_container(self, arquivo: Path, legenda: str) -> str:
        p = self.cfg["postagem"]
        form = {"media_type": "REELS", "upload_type": "resumable", "caption": legenda,
                "share_to_feed": "true" if p.get("mostrar_no_feed", True) else "false"}
        if p.get("capa_ms") is not None:
            form["thumb_offset"] = str(int(p["capa_ms"]))
        r = self._req("POST", f"{self.ig_id}/media", form=form)
        cid = str(r["id"])
        uri = r.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{self.versao}/{cid}"
        video = Path(arquivo).read_bytes()
        self._req("POST", url=uri, corpo=video, timeout=900, headers={
            "Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(len(video))})
        return cid

    def status(self, cid: str):
        r = self._req("GET", cid, {"fields": "status_code,status"})
        return r.get("status_code"), r.get("status") or ""

    def esperar_container(self, cid: str) -> str:
        fim = time.monotonic() + self.LIMITE_ESPERA
        while True:
            codigo, detalhe = self.status(cid)
            if codigo in ("FINISHED", "PUBLISHED"):
                return codigo
            if codigo in ("ERROR", "EXPIRED"):
                raise ErroInstagram(f"o Instagram recusou o vídeo ({codigo}: {detalhe})")
            if time.monotonic() > fim:
                raise ErroInstagram("o Instagram ainda está processando o vídeo", temporario=True)
            time.sleep(self.ESPERA)

    def publicar(self, cid: str) -> str:
        return str(self._req("POST", f"{self.ig_id}/media_publish", form={"creation_id": cid})["id"])

    def link(self, media_id: str) -> str:
        try:
            return self._req("GET", media_id, {"fields": "permalink"}).get("permalink", "")
        except ErroInstagram:
            return ""
