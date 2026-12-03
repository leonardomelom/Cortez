"""Testes: legenda, horários, descoberta, leitura da skill e publicação no Instagram
(contra uma API falsa local, sem internet).

    python -m unittest discover -s tests -v
"""

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.parse
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("FABRICA_DADOS", tempfile.mkdtemp())

from fabrica import agenda, cortar, descobrir, legenda  # noqa: E402
from fabrica.config import Config, Streamer  # noqa: E402
from fabrica.db import Banco  # noqa: E402

TZ = ZoneInfo("America/Sao_Paulo")


def cfg(**secoes):
    base = {
        "canal": {"assunto": "GTA 6", "palavras_chave": ["gta 6", "vice city"],
                  "hashtags_fixas": ["#gta6", "#gtavi", "#cortes"], "max_hashtags": 5},
        "cortes": {"cortes_por_hora": 0.75, "minimo_por_live": 3, "maximo_por_live": 8},
        "postagem": {"fuso": "America/Sao_Paulo", "modo": "janelas",
                     "janelas": ["11:30", "17:30", "21:30"], "maximo_por_dia": 3,
                     "intervalo_minimo_minutos": 90, "antecedencia_minutos": 15, "capa_ms": 1000},
        "skill": {"brain": "claude"},
    }
    for k, v in secoes.items():
        base.setdefault(k, {}).update(v)
    return Config(bruto=base)


ALAN = Streamer(nome="alanzoka", plataforma="twitch", canal="alanzoka", permissao=True)


class Legenda(unittest.TestCase):
    def test_credito_e_hashtags(self):
        t = legenda.montar("Até no GTA 6 tem academia paga 😂 Você pagaria?",
                           ["#GTA6", "#alanzoka", "#vicecity", "#games"], ALAN, cfg())
        self.assertIn("🎥 Créditos: alanzoka | ao vivo em twitch.tv/alanzoka", t)
        tags = t.splitlines()[-1].split()
        self.assertEqual(tags, ["#gta6", "#gtavi", "#cortes", "#alanzoka", "#vicecity"])

    def test_tira_hashtag_do_gancho(self):
        t = legenda.montar("Que susto! #gta6 #fail", [], ALAN, cfg())
        self.assertTrue(t.startswith("Que susto!\n\n"))

    def test_instagram_no_credito(self):
        s = Streamer(nome="Fulano", plataforma="youtube", canal="fulano", instagram="@fulano")
        self.assertEqual(legenda.credito(s), "🎥 Créditos: Fulano (@fulano) | ao vivo em youtube.com/@fulano")

    def test_limite_nunca_corta_credito(self):
        t = legenda.montar("x" * 3000, [], ALAN, cfg())
        self.assertLessEqual(len(t), legenda.LIMITE_INSTAGRAM)
        self.assertIn("Créditos: alanzoka", t)


class Horarios(unittest.TestCase):
    def test_proxima_janela(self):
        agora = datetime(2026, 11, 21, 10, 0, tzinfo=TZ)
        q = agenda.proximo_horario([], cfg(), agora)
        self.assertEqual((q.hour, q.minute), (11, 30))

    def test_respeita_antecedencia(self):
        agora = datetime(2026, 11, 21, 11, 20, tzinfo=TZ)  # 11:30 está a menos de 15 min
        q = agenda.proximo_horario([], cfg(), agora)
        self.assertEqual((q.hour, q.minute), (17, 30))

    def test_dia_cheio_vai_para_amanha(self):
        agora = datetime(2026, 11, 21, 8, 0, tzinfo=TZ)
        ocupados = []
        for _ in range(3):
            ocupados.append(agenda.proximo_horario(ocupados, cfg(), agora))
        q = agenda.proximo_horario(ocupados, cfg(), agora)
        self.assertEqual(q.date(), agora.date() + timedelta(days=1))
        self.assertEqual((q.hour, q.minute), (11, 30))

    def test_asap_respeita_intervalo_e_horario(self):
        c = cfg(postagem={"modo": "asap", "horario_ativo": ["09:00", "23:00"], "maximo_por_dia": 10})
        agora = datetime(2026, 11, 21, 22, 50, tzinfo=TZ)
        q = agenda.proximo_horario([], c, agora)
        self.assertEqual((q.day, q.hour, q.minute), (22, 9, 0))  # passou das 23h: amanhã 9h
        q2 = agenda.proximo_horario([q], c, agora)
        self.assertEqual(q2 - q, timedelta(minutes=90))


class Descoberta(unittest.TestCase):
    def test_titulo(self):
        palavras = ["gta 6", "vice city"]
        self.assertTrue(descobrir.bate_titulo("VICE CITY BABYYYYYYYYYYY", palavras))
        self.assertFalse(descobrir.bate_titulo("jogando valorant com os amigos", palavras))

    def test_o_que_fazer(self):
        live = {"duracao": 4 * 3600}
        self.assertEqual(descobrir.o_que_fazer(live, None), "tudo")
        self.assertIsNone(descobrir.o_que_fazer(live, {"status": "ok", "processada_ate": 4 * 3600}))
        self.assertEqual(descobrir.o_que_fazer(live, {"status": "ok", "processada_ate": 3600}), "novo")
        self.assertEqual(descobrir.o_que_fazer(live, {"status": "cortando", "processada_ate": 0}), "tudo")

    def test_desiste_depois_de_3_erros_ate_a_live_crescer(self):
        reg = {"status": "erro", "processada_ate": 0, "tentativas": 3, "duracao": 4 * 3600}
        self.assertIsNone(descobrir.o_que_fazer({"duracao": 4 * 3600}, reg))
        self.assertEqual(descobrir.o_que_fazer({"duracao": 5 * 3600}, reg), "tudo")
        reg2 = dict(reg, tentativas=2)
        self.assertEqual(descobrir.o_que_fazer({"duracao": 4 * 3600}, reg2), "tudo")

    def test_o_que_fazer_com_linha_do_sqlite(self):
        db = Banco(Path(tempfile.mkdtemp()) / "t.db")
        db.salvar_live("u", streamer="alanzoka", duracao=3600.0, status="erro", tentativas=3)
        self.assertIsNone(descobrir.o_que_fazer({"duracao": 3600.0}, db.live("u")))

    def test_apaga_audio_velho_da_skill(self):
        home = Path(tempfile.mkdtemp())
        url = "https://www.twitch.tv/videos/123"
        import hashlib
        pasta = home / ".cache" / f"www-twitch-tv-videos-123_{hashlib.sha1(url.encode()).hexdigest()[:10]}"
        pasta.mkdir(parents=True)
        (pasta / "audio.m4a").write_text("x")
        (pasta / "meta.json").write_text("{}")
        antes = cortar.STREAMCLIPS_HOME
        cortar.STREAMCLIPS_HOME = home
        try:
            cortar.apagar_audio_velho(url)
        finally:
            cortar.STREAMCLIPS_HOME = antes
        self.assertFalse((pasta / "audio.m4a").exists())
        self.assertTrue((pasta / "meta.json").exists())

    def test_quantos_cortes(self):
        c = cfg()
        self.assertEqual(cortar.quantos_cortes(12 * 60, c), 3)       # mínimo
        self.assertEqual(cortar.quantos_cortes(6 * 3600, c), 4)      # 0,75/h
        self.assertEqual(cortar.quantos_cortes(15 * 3600, c), 8)     # máximo

    def test_comando_da_skill(self):
        s = Streamer(nome="alanzoka", plataforma="twitch", canal="alanzoka", cam="0.7,0.4,0.2,0.3")
        c = cfg(skill={"pasta": str(Path(tempfile.mkdtemp())), "cookies": "chrome"})
        pasta = Path(c["skill"]["pasta"]) / "scripts"
        pasta.mkdir(parents=True)
        (pasta / "streamclips.py").write_text("")
        cmd = cortar.comando("https://twitch.tv/videos/1", s, c, 4, so_novo=True)
        for esperado in (["--clips", "4"], ["--language", "pt"], ["--cam", "0.7,0.4,0.2,0.3"],
                         ["--cookies", "chrome"], ["--brain", "claude"]):
            i = cmd.index(esperado[0])
            self.assertEqual(cmd[i:i + 2], esperado)
        self.assertIn("--new-only", cmd)
        self.assertIn("português do Brasil", cmd[cmd.index("--focus") + 1])


SKILL_FALSA = r'''
import json, os, sys
from pathlib import Path
modo, out = os.environ["FAKE_MODE"], Path(os.environ["FAKE_OUT"])
if modo == "ok":
    (out / "checks").mkdir(parents=True, exist_ok=True)
    (out / "01_x.mp4").write_bytes(b"0" * 100)
    (out / "checks" / "01_x.jpg").write_bytes(b"j")
    (out / "clips.json").write_text(json.dumps({"clips": [{"file": "01_x.mp4", "start": 10.0,
        "end": 40.0, "seconds": 30, "title": "T", "caption": "C", "hashtags": ["#a"],
        "score": 70, "why": "w"}]}))
    print("[01:00] + x: 30m of stream -> 1 clip(s) in 1m (listen 1m)")
    print(f"  folder: {out}")
elif modo == "zero":
    print("[01:00] x x: clip 1 failed: boom")
    print("[01:00] + x: 30m of stream -> 0 clip(s) in 1m (listen 1m)")
    print(f"  folder: {out}")
elif modo == "fraco":
    print("[01:00] x https://x: the AI found nothing strong enough to clip in this stream")
    sys.exit(1)
else:
    print("[01:00] x https://x: yt-dlp failed: HTTP Error 404")
    sys.exit(1)
'''


class LeituraDaSkill(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "skill" / "scripts").mkdir(parents=True)
        (self.tmp / "skill" / "scripts" / "streamclips.py").write_text(SKILL_FALSA)
        self.cfg = cfg(skill={"pasta": str(self.tmp / "skill"), "rapido": False})
        self.antes = (cortar.STREAMCLIPS_HOME, cortar.garantir_modelo_rosto)
        cortar.STREAMCLIPS_HOME = self.tmp / "StreamClips"
        cortar.garantir_modelo_rosto = lambda: None
        os.environ["FAKE_OUT"] = str(self.tmp / "saida")
        self.live = {"url": "https://twitch.tv/videos/9", "titulo": "VICE CITY", "duracao": 1800.0}

    def tearDown(self):
        cortar.STREAMCLIPS_HOME, cortar.garantir_modelo_rosto = self.antes

    def rodar(self, modo):
        os.environ["FAKE_MODE"] = modo
        return cortar.cortar(self.live, ALAN, self.cfg)

    def test_sucesso_copia_clipe_e_le_dados(self):
        [c] = self.rodar("ok")
        self.assertEqual((c["titulo"], c["nota"], c["hashtags"]), ("T", 70, ["#a"]))
        self.assertTrue(Path(c["arquivo"]).exists())
        self.assertTrue(Path(c["arquivo"]).with_suffix(".jpg").exists())
        self.assertEqual(c["id"], cortar.id_clipe(self.live["url"], 10.0, 40.0))
        settings = json.loads((cortar.STREAMCLIPS_HOME / "settings.json").read_text())
        self.assertEqual(settings["scan_model"], "base")

    def test_zero_clipes_e_erro_mesmo_com_codigo_0(self):
        self.rodar("ok")  # deixa um clips.json velho na pasta, como numa 2ª rodada do dia
        with self.assertRaises(cortar.ErroCorte) as ctx:
            self.rodar("zero")
        self.assertNotIsInstance(ctx.exception, cortar.SemMomentos)

    def test_nada_forte_nao_e_erro(self):
        with self.assertRaises(cortar.SemMomentos):
            self.rodar("fraco")

    def test_falha_real(self):
        with self.assertRaises(cortar.ErroCorte) as ctx:
            self.rodar("quebrou")
        self.assertNotIsInstance(ctx.exception, cortar.SemMomentos)
        self.assertIn("404", str(ctx.exception))


class GraphFalso(BaseHTTPRequestHandler):
    """Imita a API do Instagram (graph.instagram.com + rupload) para os testes."""

    def log_message(self, *_):
        pass

    def _json(self, codigo, dados):
        corpo = json.dumps(dados).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def _corpo(self):
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def _tratar(self, metodo):
        e = self.server.estado
        partes = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(partes.query))
        caminho = partes.path
        corpo = self._corpo() if metodo == "POST" else b""
        e["pedidos"].append((metodo, caminho))
        if caminho.startswith("/rupload/"):
            e["upload"] = {"bytes": len(corpo), "auth": self.headers.get("Authorization"),
                           "offset": self.headers.get("offset"), "file_size": self.headers.get("file_size")}
            return self._json(200, {"success": True})
        if q.get("access_token") not in e["tokens_validos"]:
            return self._json(400, {"error": {"message": "Error validating access token",
                                              "type": "OAuthException", "code": 190}})
        if caminho == "/refresh_access_token":
            e["tokens_validos"].append("tok-renovado")
            return self._json(200, {"access_token": "tok-renovado", "expires_in": 5184000})
        if caminho == "/v24.0/me":
            return self._json(200, {"user_id": "17841", "id": "999", "username": e["usuario"],
                                    "account_type": "MEDIA_CREATOR"})
        if caminho == "/v24.0/17841/content_publishing_limit":
            return self._json(200, {"data": [{"quota_usage": 3, "config": {"quota_total": 100}}]})
        if caminho == "/v24.0/17841/media" and metodo == "POST":
            if e.get("falha_500"):
                return self._json(500, {"error": {"message": "Service temporarily unavailable",
                                                  "code": 2, "is_transient": True}})
            e["form"] = dict(urllib.parse.parse_qsl(corpo.decode()))
            porta = self.server.server_address[1]
            return self._json(200, {"id": "c1", "uri": f"http://127.0.0.1:{porta}/rupload/c1"})
        if caminho.startswith("/v24.0/c") and metodo == "GET":
            seq = e["status"].setdefault(caminho.rsplit("/", 1)[1], ["IN_PROGRESS", "FINISHED"])
            codigo = seq.pop(0) if len(seq) > 1 else seq[0]
            return self._json(200, {"status_code": codigo, "status": f"{codigo}: detalhe", "id": "c1"})
        if caminho == "/v24.0/17841/media_publish":
            e["publicados"].append(dict(urllib.parse.parse_qsl(corpo.decode()))["creation_id"])
            return self._json(200, {"id": "m1"})
        if caminho == "/v24.0/m1":
            return self._json(200, {"permalink": "https://www.instagram.com/reel/ABC123/", "id": "m1"})
        return self._json(404, {"error": {"message": f"rota desconhecida {caminho}", "code": 100}})

    def do_GET(self):
        self._tratar("GET")

    def do_POST(self):
        self._tratar("POST")


class ComGraph(unittest.TestCase):
    """Base: sobe a API falsa e prepara config, banco e um .mp4 de mentira."""

    def setUp(self):
        from fabrica import instagram
        self.ig_mod = instagram
        instagram.Instagram.ESPERA = 0
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), GraphFalso)
        self.srv.estado = {"pedidos": [], "tokens_validos": ["tok1"], "usuario": "cortesgta6br",
                           "status": {}, "publicados": []}
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        os.environ["INSTAGRAM_TOKEN"] = "tok1"
        self.tmp = Path(tempfile.mkdtemp())
        self.db = Banco(self.tmp / "f.db")
        self.cfg = Config(bruto=cfg(
            instagram={"url_base": f"http://127.0.0.1:{self.srv.server_address[1]}",
                       "versao_api": "v24.0", "conta_esperada": "@cortesgta6br"},
            postagem={"modo": "asap", "horario_ativo": ["00:00", "23:59"], "maximo_por_dia": 10},
            app={"notificar_mac": False}).bruto, streamers=[ALAN])

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.db.con.close()

    @property
    def estado(self):
        return self.srv.estado

    def video(self, nome="v.mp4", tamanho=123_456):
        arq = self.tmp / nome
        arq.write_bytes(os.urandom(tamanho))
        return arq


class InstagramAPI(ComGraph):
    def test_trava_da_conta(self):
        ig = self.ig_mod.Instagram(self.cfg)
        self.assertEqual(ig.conferir_conta()["username"], "cortesgta6br")
        self.estado["usuario"] = "outraconta"
        with self.assertRaises(self.ig_mod.ContaErrada) as ctx:
            self.ig_mod.Instagram(self.cfg).conferir_conta()
        self.assertIn("@outraconta", str(ctx.exception))

    def test_publica_reel_com_upload_direto(self):
        ig = self.ig_mod.Instagram(self.cfg)
        arq = self.video()
        cid = ig.criar_container(arq, "Que susto 😱\n\n🎥 Créditos: alanzoka")
        form = self.estado["form"]
        self.assertEqual((form["media_type"], form["upload_type"], form["share_to_feed"],
                          form["thumb_offset"]), ("REELS", "resumable", "true", "1000"))
        self.assertIn("🎥 Créditos: alanzoka", form["caption"])
        up = self.estado["upload"]
        self.assertEqual(up, {"bytes": 123_456, "auth": "OAuth tok1", "offset": "0",
                              "file_size": "123456"})
        self.assertEqual(ig.esperar_container(cid), "FINISHED")   # passou por IN_PROGRESS
        self.assertEqual(ig.publicar(cid), "m1")
        self.assertEqual(ig.link("m1"), "https://www.instagram.com/reel/ABC123/")
        self.assertEqual(ig.cota(), (3, 100))

    def test_video_recusado_nao_e_temporario(self):
        self.estado["status"]["c1"] = ["ERROR"]
        with self.assertRaises(self.ig_mod.ErroInstagram) as ctx:
            self.ig_mod.Instagram(self.cfg).esperar_container("c1")
        self.assertFalse(ctx.exception.temporario)

    def test_token_expirado_explica(self):
        os.environ["INSTAGRAM_TOKEN"] = "tok-velho"
        with self.assertRaises(self.ig_mod.ErroInstagram) as ctx:
            self.ig_mod.Instagram(self.cfg).conta()
        self.assertEqual(ctx.exception.codigo, 190)
        self.assertIn("INSTAGRAM_TOKEN", str(ctx.exception))

    def test_renova_token_e_respeita_token_novo_do_env(self):
        self.ig_mod.Instagram(self.cfg, self.db).renovar_token()
        self.assertEqual(self.ig_mod.Instagram(self.cfg, self.db).token, "tok-renovado")
        n = len(self.estado["pedidos"])
        self.ig_mod.Instagram(self.cfg, self.db).renovar_token()      # mesma semana: não chama
        self.assertEqual(len(self.estado["pedidos"]), n)
        os.environ["INSTAGRAM_TOKEN"] = "tok-colado-agora"            # você trocou o token no .env
        self.assertEqual(self.ig_mod.Instagram(self.cfg, self.db).token, "tok-colado-agora")


class FluxoDePublicacao(ComGraph):
    def setUp(self):
        super().setUp()
        base = dict(live_url="u", legenda="Que susto 😱 Comenta aí", hashtags=["#susto"],
                    status="pronto")
        for cid, nota in (("forte", 90), ("fraco", 65)):
            self.db.inserir_clipe(id=cid, streamer="alanzoka", nota=nota, titulo=cid,
                                  arquivo=str(self.video(f"{cid}.mp4")), **base)
        from fabrica import rodar
        self.rodar = rodar

    def vencer(self, cid, minutos_atras=1):
        quando = datetime.now(TZ) - timedelta(minutes=minutos_atras)
        self.db.atualizar_clipe(cid, agendado_para=quando.isoformat())

    def test_planeja_melhor_primeiro_e_publica_na_hora(self):
        self.rodar.etapa_planejar(self.cfg, self.db)
        forte, fraco = self.db.clipe("forte"), self.db.clipe("fraco")
        self.assertEqual((forte["status"], fraco["status"]), ("agendado", "agendado"))
        self.assertLess(forte["agendado_para"], fraco["agendado_para"])
        intervalo = (datetime.fromisoformat(fraco["agendado_para"])
                     - datetime.fromisoformat(forte["agendado_para"]))
        self.assertGreaterEqual(intervalo, timedelta(minutes=90))

        self.rodar.etapa_publicar(self.cfg, self.db)           # ainda não é a hora
        self.assertEqual(self.estado["publicados"], [])
        self.vencer("forte")
        self.rodar.etapa_publicar(self.cfg, self.db)
        forte = self.db.clipe("forte")
        self.assertEqual((forte["status"], forte["post_id"], forte["link"]),
                         ("publicado", "m1", "https://www.instagram.com/reel/ABC123/"))
        self.assertIn("🎥 Créditos: alanzoka | ao vivo em twitch.tv/alanzoka",
                      self.estado["form"]["caption"])
        self.assertEqual(self.db.clipe("fraco")["status"], "agendado")

    def test_mac_dormindo_vai_para_outro_horario(self):
        self.rodar.etapa_planejar(self.cfg, self.db)
        self.vencer("forte", minutos_atras=180)
        self.rodar.etapa_publicar(self.cfg, self.db)
        self.assertEqual(self.estado["publicados"], [])
        self.assertEqual(self.db.clipe("forte")["status"], "pronto")
        self.rodar.etapa_planejar(self.cfg, self.db)            # ganha horário novo no futuro
        novo = datetime.fromisoformat(self.db.clipe("forte")["agendado_para"])
        self.assertGreater(novo, datetime.now(TZ))

    def test_conta_errada_pausa_e_nao_publica(self):
        self.rodar.etapa_planejar(self.cfg, self.db)
        self.vencer("forte")
        self.estado["usuario"] = "outraconta"
        self.rodar.etapa_publicar(self.cfg, self.db)
        self.assertTrue(self.db.pausado)
        self.assertEqual(self.estado["publicados"], [])
        self.assertNotIn(("POST", "/v24.0/17841/media"), self.estado["pedidos"])

    def test_nao_publica_duas_vezes(self):
        self.rodar.etapa_planejar(self.cfg, self.db)
        self.vencer("forte")
        self.db.atualizar_clipe("forte", container_id="c9")     # tentativa anterior caiu no meio
        self.estado["status"]["c9"] = ["PUBLISHED"]
        self.rodar.etapa_publicar(self.cfg, self.db)
        self.assertEqual(self.db.clipe("forte")["status"], "publicado")
        self.assertEqual(self.estado["publicados"], [])
        self.assertNotIn(("POST", "/v24.0/17841/media"), self.estado["pedidos"])

    def test_falha_temporaria_tenta_de_novo(self):
        self.rodar.etapa_planejar(self.cfg, self.db)
        self.vencer("forte")
        self.estado["falha_500"] = True
        self.rodar.etapa_publicar(self.cfg, self.db)
        forte = self.db.clipe("forte")
        self.assertEqual(forte["status"], "agendado")
        self.assertIn("temporarily", forte["erro"])
        self.estado["falha_500"] = False
        self.rodar.etapa_publicar(self.cfg, self.db)
        self.assertEqual(self.db.clipe("forte")["status"], "publicado")

    def test_simulacao_nao_muda_nada(self):
        self.rodar.etapa_planejar(self.cfg, self.db, simular=True)
        self.assertEqual(self.db.clipe("forte")["status"], "pronto")
        self.assertEqual(self.estado["pedidos"], [])

    def test_agendador_so_busca_lives_no_intervalo(self):
        db = self.rodar.banco()
        db.set("ultima_busca", None)
        db.set("pausado", False)
        db.con.close()
        buscas = []
        original = self.rodar.etapa_cortar
        self.rodar.etapa_cortar = lambda _cfg, _db: buscas.append(1)
        try:
            self.rodar.rodar(self.cfg, automatico=True)   # nunca buscou: busca
            self.rodar.rodar(self.cfg, automatico=True)   # acabou de buscar: só publica
            self.rodar.rodar(self.cfg)                    # comando manual: sempre busca
        finally:
            self.rodar.etapa_cortar = original
        self.assertEqual(len(buscas), 2)

    def test_bloqueia_sem_permissao_e_expira_velho(self):
        velho = (datetime.now(TZ) - timedelta(days=3)).isoformat()
        base = dict(live_url="u", arquivo="/x.mp4", legenda="x", hashtags=[], status="pronto")
        self.db.inserir_clipe(id="semperm", streamer="outro", nota=99, titulo="C", **base)
        self.db.inserir_clipe(id="velho", streamer="alanzoka", nota=95, titulo="D", criado=velho, **base)
        self.rodar.etapa_planejar(self.cfg, self.db)
        self.assertEqual(self.db.clipe("semperm")["status"], "bloqueado")
        self.assertEqual(self.db.clipe("velho")["status"], "expirado")


class Banco_(unittest.TestCase):
    def test_nao_duplica_clipe(self):
        db = Banco(Path(tempfile.mkdtemp()) / "t.db")
        dados = dict(id="abc", live_url="u", streamer="alanzoka", arquivo="a.mp4", nota=70,
                     hashtags=["#gta6"])
        self.assertTrue(db.inserir_clipe(**dados))
        self.assertFalse(db.inserir_clipe(**dados))
        db.atualizar_clipe("abc", status="agendado", agendado_para="2026-11-21T17:30:00-03:00")
        self.assertEqual(db.horarios_ocupados(), ["2026-11-21T17:30:00-03:00"])


if __name__ == "__main__":
    unittest.main()
