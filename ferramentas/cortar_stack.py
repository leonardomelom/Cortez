"""Corte de live no formato que mais rendeu (vídeo da academia): facecam grande em cima,
gameplay embaixo, barra de título branca na emenda, legenda palavra por palavra da fala.

roteiro.json: {"titulo": "...", "credito": "twitch.tv/x", "cam": [x,y,w,h] (frações),
               "trechos": [[arquivo, ini, fim], ...], "legenda": "texto corrigido" | null}
"""
import difflib, json, os, re, subprocess, sys, tempfile
from pathlib import Path

import numpy as np

S = Path(os.environ.get("FABRICA_TRABALHO", Path.home() / "FabricaCortes" / "trabalho"))
S.mkdir(parents=True, exist_ok=True)
ARROBA = os.environ.get("FABRICA_ARROBA", "@marretaplays6")
sys.path.insert(0, str(Path.home() / ".claude/skills/stream-clips/scripts"))
from sc import frame, settings, subs, titlecard  # noqa: E402
from sc.common import font_file, probe  # noqa: E402

FONTE = font_file("bold")



def juntar(trechos, saida):
    ent, fil, rot = [], [], []
    for k, (arq, i, f) in enumerate(trechos):
        ent += ["-ss", str(i), "-t", str(f - i), "-i", arq]
        fil.append(f"[{k}:v]fps=30,scale=1920:1080:force_original_aspect_ratio=decrease,"
                   f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1[v{k}];"
                   f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo[a{k}]")
        rot.append(f"[v{k}][a{k}]")
    g = ";".join(fil) + ";" + "".join(rot) + f"concat=n={len(trechos)}:v=1:a=1[v][a]"
    subprocess.run(["ffmpeg", "-v", "error", "-y", *ent, "-filter_complex", g, "-map", "[v]",
                    "-map", "[a]", "-c:v", "libx264", "-crf", "16", "-preset", "fast",
                    "-c:a", "aac", "-b:a", "256k", str(saida)], check=True)


def palavras(arq, texto=None):
    from faster_whisper import WhisperModel
    m = WhisperModel("small", device="cpu", compute_type="int8",
                     download_root=os.path.expanduser("~/.streamclips/models/whisper"))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(arq), "-ac", "1", "-ar", "16000",
                          "-f", "s16le", "-"], capture_output=True).stdout
    a = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    segs, _ = m.transcribe(a, language="pt", word_timestamps=True, vad_filter=True,
                           beam_size=5, condition_on_previous_text=False)
    out = [{"s": w.start, "e": w.end, "w": w.word.strip()}
           for s in segs for w in (s.words or []) if w.word.strip()]
    if not texto:
        return out
    alvo = texto.split()
    norm = lambda t: re.sub(r"\W", "", t.lower())  # noqa: E731
    sm = difflib.SequenceMatcher(a=[norm(w["w"]) for w in out], b=[norm(t) for t in alvo],
                                 autojunk=False)
    novo = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal" or (op == "replace" and i2 - i1 == j2 - j1):
            novo += [dict(out[i1 + k], w=alvo[j1 + k]) for k in range(i2 - i1)]
        elif op == "replace":
            a0, a1 = out[i1]["s"], out[i2 - 1]["e"]
            p = (a1 - a0) / (j2 - j1)
            novo += [{"s": a0 + k * p, "e": a0 + (k + 1) * p - 0.02, "w": alvo[j1 + k]}
                     for k in range(j2 - j1)]
        elif op == "insert" and novo:
            novo[-1]["w"] += " " + " ".join(alvo[j1:j2])
    return novo


def main(rot_path, saida):
    rot = json.loads(Path(rot_path).read_text(encoding="utf-8"))
    tmp = Path(tempfile.mkdtemp(dir=S))
    src = tmp / "src.mp4"
    juntar(rot["trechos"], src)
    info = probe(src)
    cfg = settings.load({})
    cfg.update({"cap_size": 68, "title_size": 58})
    if rot.get("legendas_fixas"):  # [[ini, fim, "texto"], ...] em tempo do vídeo final
        words = []
        for a0, a1, txt in rot["legendas_fixas"]:
            t = txt.split(); p = (a1 - a0) / len(t)
            words += [{"s": a0 + k * p, "e": a0 + (k + 1) * p - 0.02, "w": w} for k, w in enumerate(t)]
    else:
        words = palavras(src, rot.get("legenda"))
    if rot.get("so_entre"):  # legenda só nesses intervalos (ex.: fala do streamer)
        words = [w for w in words if any(a <= w["s"] <= b for a, b in rot["so_entre"])]
    subs.write(words, info["duration"], tmp / "leg.ass", cfg)
    x, y, w, h = rot["cam"]
    cam = (x * info["width"], y * info["height"], w * info["width"], h * info["height"])
    graph, seam = frame.stack_graph(cfg, info, cam)
    png, _, th = titlecard.render(rot["titulo"], cfg, tmp / "titulo.png")
    cred = rot["credito"]
    chain = (f"{graph};[framed]ass={tmp / 'leg.ass'}[s];[s][1:v]overlay=(W-w)/2:{int(seam - th / 2)},"
             f"drawtext=fontfile={FONTE}:text='{ARROBA}  |  {cred}':fontsize=30:"
             f"fontcolor=white:borderw=3:bordercolor=black:x=(w-tw)/2:y=26,format=yuv420p[v];"
             f"[0:a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-i", str(png),
                    "-filter_complex", chain, "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
                    "-crf", "20", "-preset", "fast", "-r", "30", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", saida], check=True)
    print(f"ok {saida} {info['duration']:.1f}s, {len(words)} palavras")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
