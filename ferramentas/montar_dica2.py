"""Reel de curiosidade em blocos: narração (voz Piper, jogo baixo) alternada com
reações do streamer (áudio original no volume cheio, narração em silêncio).

roteiro.json: {"titulo": [...], "selo": "...", "credito": "...", "fonte": "clipe.mp4",
  "clarear": 0, "blocos": [{"fala": "texto", "ini": 11.0},
                            {"reacao": [49.8, 56.0]}, ...]}
"""
import json, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import montar_dica as base  # noqa: E402  (narrar, palavras, banner, CFG, constantes)
from sc import subs  # noqa: E402

W, H, JOGO_Y, S = base.W, base.H, base.JOGO_Y, base.S


def dur_wav(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                 "-of", "csv=p=0", str(p)], capture_output=True, text=True).stdout)


def palavras_reacao(fonte, ini, fim):
    """Legenda do que o streamer fala no trecho (tempo relativo ao trecho)."""
    import os
    import numpy as np
    from faster_whisper import WhisperModel
    m = WhisperModel("base", device="cpu", compute_type="int8",
                     download_root=os.path.expanduser("~/.streamclips/models/whisper"))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(ini), "-t", str(fim - ini), "-i",
                          fonte, "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                         capture_output=True).stdout
    a = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    segs, _ = m.transcribe(a, language="pt", word_timestamps=True, vad_filter=True,
                           condition_on_previous_text=False)
    return [{"s": w.start, "e": w.end, "w": w.word.strip()}
            for s in segs for w in (s.words or []) if w.word.strip() and w.probability > 0.35]


def main(rot_path, saida):
    rot = json.loads(Path(rot_path).read_text(encoding="utf-8"))
    fonte = rot["fonte"]
    tmp = Path(tempfile.mkdtemp(dir=S))
    blocos, t, palavras = [], 0.0, []
    for k, b in enumerate(rot["blocos"]):
        if "fala" in b:
            wav = tmp / f"fala{k}.wav"
            base.narrar(b["fala"], wav)
            ws, _ = base.palavras(wav, b["fala"])
            d = dur_wav(wav) + 0.25
            blocos.append({"ini": b["ini"], "dur": d, "voz": wav, "vol": 0.18})
        else:
            ini, fim = b["reacao"]
            d = fim - ini
            ws = palavras_reacao(fonte, ini, fim)
            if b.get("legenda"):  # texto certo da fala; o Whisper só dá os tempos
                txt = b["legenda"].split()
                if len(txt) == len(ws):
                    for w, t2 in zip(ws, txt):
                        w["w"] = t2
                else:
                    a0 = ws[0]["s"] if ws else 0.2
                    a1 = ws[-1]["e"] if ws else d - 0.2
                    passo = (a1 - a0) / len(txt)
                    ws = [{"s": a0 + i * passo, "e": a0 + (i + 1) * passo - 0.02, "w": t2}
                          for i, t2 in enumerate(txt)]
            blocos.append({"ini": ini, "dur": d, "voz": None, "vol": 1.0})
        palavras += [{"s": w["s"] + t, "e": w["e"] + t, "w": w["w"]} for w in ws]
        t += d
    total = t
    subs.write(palavras, total, tmp / "leg.ass", base.CFG)
    base.banner(rot, tmp / "banner.png")

    ent, fil, vrot, arot, nrot = [], [], [], [], []
    n = 0
    for k, b in enumerate(blocos):
        ent += ["-ss", f"{b['ini']:.3f}", "-t", f"{b['dur']:.3f}", "-i", fonte]
        fil.append(f"[{n}:v]fps=30,scale=1920:1080:force_original_aspect_ratio=decrease,"
                   f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,trim=0:{b['dur']:.3f},"
                   f"setpts=PTS-STARTPTS[v{k}]")
        fil.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,apad,"
                   f"atrim=0:{b['dur']:.3f},asetpts=PTS-STARTPTS,volume={b['vol']}[g{k}]")
        n += 1
        if b["voz"]:
            ent += ["-i", str(b["voz"])]
            fil.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,volume=1.6,apad,"
                       f"atrim=0:{b['dur']:.3f},asetpts=PTS-STARTPTS[n{k}]")
            n += 1
        else:
            fil.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{b['dur']:.3f}[n{k}]")
        vrot.append(f"[v{k}]"); arot.append(f"[g{k}]"); nrot.append(f"[n{k}]")
    ent += ["-i", str(tmp / "banner.png")]
    nb = n
    m = len(blocos)
    clarear = rot.get("clarear", 0)
    eq = f",eq=brightness={clarear}:gamma={1 + clarear * 4}" if clarear else ""
    graph = ";".join(fil) + ";" + "".join(vrot) + f"concat=n={m}:v=1:a=0[cv];" + \
        "".join(arot) + f"concat=n={m}:v=0:a=1[jogo];" + \
        "".join(nrot) + f"concat=n={m}:v=0:a=1[voz];" + (
        f"[cv]setpts=PTS-STARTPTS{eq},split=2[a1][a2];"
        f"[a1]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=28:2,"
        f"eq=brightness=-0.28[bg];[a2]scale={W}:-2:flags=lanczos[fg];"
        f"[bg][fg]overlay=0:{JOGO_Y}[base];"
        f"[base][{nb}:v]overlay=0:0,ass={tmp / 'leg.ass'},format=yuv420p[v];"
        f"[voz][jogo]amix=inputs=2:duration=longest:normalize=0,"
        f"loudnorm=I=-14:TP=-1.5:LRA=11[a]")
    subprocess.run(["ffmpeg", "-v", "error", "-y", *ent, "-filter_complex", graph, "-map", "[v]",
                    "-map", "[a]", "-t", f"{total:.2f}", "-c:v", "libx264", "-crf", "20",
                    "-preset", "fast", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                    saida], check=True)
    print(f"ok {saida} {total:.1f}s")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
