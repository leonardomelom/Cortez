"""Monta um Reel de curiosidade: narração (Piper) + trechos de live + banner + legenda.

uso: montar_dica.py roteiro.json saida.mp4
roteiro.json: {"titulo": [..2 linhas..], "selo": "CURIOSIDADE", "texto": "...",
               "credito": "twitch.tv/x", "trechos": [["arquivo.mp4", ini, fim], ...],
               "clarear": 0.0}
"""
import json, os, subprocess, sys, tempfile
from pathlib import Path

import numpy as np

# pasta de trabalho (arquivos temporários), voz Piper e avatar: ajuste por variável de ambiente
S = Path(os.environ.get("FABRICA_TRABALHO", Path.home() / "FabricaCortes" / "trabalho"))
S.mkdir(parents=True, exist_ok=True)
TTS = Path(os.environ.get("FABRICA_TTS", Path.home() / ".fabrica-tts"))
AVATAR = Path(os.environ.get("FABRICA_AVATAR", Path(__file__).parent / "avatar.png"))
ARROBA = os.environ.get("FABRICA_ARROBA", "@marretaplays6")
sys.path.insert(0, str(Path.home() / ".claude/skills/stream-clips/scripts"))
from sc import subs  # noqa: E402
from sc.common import font_file  # noqa: E402

FONTE = font_file("bold")  # Arial Black/Bold no Mac e Windows, DejaVu no Linux

W, H = 1080, 1920
JOGO_Y = 560                    # topo da gameplay (1080x608)
CFG = {"width": W, "height": H, "cap_font": "Arial Black" if sys.platform in ("darwin", "win32") else "DejaVu Sans", "cap_size": 66, "cap_words": 3,
       "cap_color": "FFFFFF", "cap_active": "FFD400", "cap_outline": 7, "cap_upper": True,
       "cap_y": 0.705}


def run(cmd):
    subprocess.run(cmd, check=True)


def narrar(texto, wav):
    p = subprocess.run([str(TTS / "venv/bin/piper"), "-m", str(TTS / "vozes/pt_BR-cadu-medium.onnx"),
                        "-f", str(wav), "--length-scale", "0.86", "--sentence-silence", "0.15"],
                       input=texto, text=True, capture_output=True)
    if p.returncode:
        raise SystemExit(p.stderr)


def palavras(wav, texto):
    from faster_whisper import WhisperModel
    m = WhisperModel("base", device="cpu", compute_type="int8",
                     download_root=os.path.expanduser("~/.streamclips/models/whisper"))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), "-ac", "1", "-ar", "16000",
                          "-f", "s16le", "-"], capture_output=True).stdout
    a = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    segs, _ = m.transcribe(a, language="pt", word_timestamps=True,
                           condition_on_previous_text=False)
    out = []
    for s in segs:
        for w in s.words or []:
            if w.word.strip():
                out.append({"s": w.start, "e": w.end, "w": w.word.strip()})
    # alinha com o roteiro e usa a grafia dele (o Whisper erra nomes e números)
    import difflib, re
    alvo = texto.replace("GTA seis", "GTA 6").replace("óvni", "OVNI").split()
    norm = lambda t: re.sub(r"\W", "", t.lower())  # noqa: E731
    sm = difflib.SequenceMatcher(a=[norm(w["w"]) for w in out], b=[norm(t) for t in alvo],
                                 autojunk=False)
    novo = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal" or (op == "replace" and i2 - i1 == j2 - j1):
            for k in range(i2 - i1):
                novo.append(dict(out[i1 + k], w=alvo[j1 + k]))
        elif op == "replace":  # Whisper juntou/separou palavras: redistribui no mesmo tempo
            a0, a1 = out[i1]["s"], out[i2 - 1]["e"]
            passo = (a1 - a0) / (j2 - j1)
            for k in range(j2 - j1):
                novo.append({"s": a0 + k * passo, "e": a0 + (k + 1) * passo - 0.02,
                             "w": alvo[j1 + k]})
        elif op == "insert" and novo:  # palavra que o Whisper não ouviu: gruda na anterior
            novo[-1]["w"] += " " + " ".join(alvo[j1:j2])
        # "delete" = palavra que só o Whisper inventou: descarta
    return novo, len(a) / 16000


def banner(roteiro, png):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGBA", (W, JOGO_Y), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    selo = ImageFont.truetype(FONTE, 44)
    tit = ImageFont.truetype(FONTE, 62)
    peq = ImageFont.truetype(FONTE, 34)
    # selo amarelo
    txt = roteiro.get("selo", "CURIOSIDADE")
    tw = d.textlength(txt, font=selo)
    x0 = (W - tw) / 2 - 28
    d.rounded_rectangle((x0, 120, x0 + tw + 56, 190), radius=35, fill=(255, 212, 0, 255))
    d.text((W / 2, 155), txt, font=selo, fill=(17, 17, 17, 255), anchor="mm")
    # título (até 2 linhas)
    y = 270
    for linha in roteiro["titulo"]:
        d.text((W / 2, y), linha, font=tit, fill=(255, 255, 255, 255), anchor="mm",
               stroke_width=5, stroke_fill=(0, 0, 0, 255))
        y += 82
    # avatar + @ embaixo do vídeo
    rodape = Image.new("RGBA", (W, 200), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rodape)
    arroba = ARROBA
    aw = rd.textlength(arroba, font=peq)
    xa = (W - (86 + 18 + aw)) / 2
    if AVATAR.exists():  # avatar redondo ao lado do @ (opcional)
        av = Image.open(AVATAR).convert("RGBA").resize((86, 86))
        mask = Image.new("L", av.size, 0)
        ImageDraw.Draw(mask).ellipse((0, 0, 85, 85), fill=255)
        rodape.paste(av, (int(xa), 20), mask)
    rd.text((xa + 104, 63), arroba, font=peq, fill=(255, 255, 255, 255), anchor="lm",
            stroke_width=3, stroke_fill=(0, 0, 0, 255))
    cred = "gameplay: " + roteiro["credito"]
    rd.text((W / 2, 150), cred, font=ImageFont.truetype(FONTE, 30), fill=(230, 230, 230, 255),
            anchor="mm", stroke_width=3, stroke_fill=(0, 0, 0, 255))
    full = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    full.alpha_composite(img, (0, 0))
    full.alpha_composite(rodape, (0, H - 260))
    full.save(png)


def main(rot_path, saida):
    rot = json.loads(Path(rot_path).read_text(encoding="utf-8"))
    tmp = Path(tempfile.mkdtemp(dir=S))
    wav = tmp / "voz.wav"
    narrar(rot["texto"], wav)
    words, dur_voz = palavras(wav, rot["texto"])
    total = sum(f - i for _, i, f in rot["trechos"])
    dur = max(dur_voz + 1.2, 8.0)
    if total < dur:
        raise SystemExit(f"trechos ({total:.1f}s) mais curtos que a narração ({dur:.1f}s)")
    subs.write(words, dur, tmp / "leg.ass", CFG)
    banner(rot, tmp / "banner.png")

    entradas, filtros, rotulos = [], [], []
    for k, (arq, i, f) in enumerate(rot["trechos"]):
        entradas += ["-ss", str(i), "-t", str(f - i), "-i", arq]
        filtros.append(f"[{k}:v]fps=30,scale=1920:1080:force_original_aspect_ratio=decrease,"
                       f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1[v{k}];"
                       f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo[a{k}]")
        rotulos.append(f"[v{k}][a{k}]")
    n = len(rot["trechos"])
    clarear = rot.get("clarear", 0)
    eq = f",eq=brightness={clarear}:gamma={1 + clarear * 4}" if clarear else ""
    nb = n  # índice da entrada do banner
    nv = n + 1  # índice da narração
    entradas += ["-i", str(tmp / "banner.png"), "-i", str(wav)]
    graph = ";".join(filtros) + ";" + "".join(rotulos) + f"concat=n={n}:v=1:a=1[cv][ca];" + (
        f"[cv]trim=0:{dur:.2f},setpts=PTS-STARTPTS{eq},split=2[g1][g2];"
        f"[g1]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=28:2,"
        f"eq=brightness=-0.28[bg];"
        f"[g2]scale={W}:-2:flags=lanczos[fg];"
        f"[bg][fg]overlay=0:{JOGO_Y}[base];"
        f"[base][{nb}:v]overlay=0:0,ass={tmp / 'leg.ass'},format=yuv420p[v];"
        f"[ca]atrim=0:{dur:.2f},asetpts=PTS-STARTPTS,volume=0.22[jogo];"
        f"[{nv}:a]aresample=48000,aformat=channel_layouts=stereo,volume=1.6,apad[voz];"
        f"[voz][jogo]amix=inputs=2:duration=shortest:normalize=0,"
        f"loudnorm=I=-14:TP=-1.5:LRA=11[a]")
    run(["ffmpeg", "-v", "error", "-y", *entradas, "-filter_complex", graph, "-map", "[v]",
         "-map", "[a]", "-t", f"{dur:.2f}", "-c:v", "libx264", "-crf", "20", "-preset", "fast",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", saida])
    print(f"ok {saida} {dur:.1f}s ({len(words)} palavras)")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
