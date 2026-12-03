"""Transcreve (Whisper tiny) e tira um quadro de cada clipe em <pasta>/clips, usando
<pasta>/urls.txt para mapear o canal. Saída: <pasta>/transcricoes.json e <pasta>/quadros/.

    python transcrever_clipes.py <pasta>
"""
import os, sys, json, subprocess, re, numpy as np
from concurrent.futures import ThreadPoolExecutor
from faster_whisper import WhisperModel
os.chdir(sys.argv[1])
urls = {u.rsplit("/",1)[1]: u for u in open("urls.txt").read().split()}
m = WhisperModel("tiny", device="cpu", compute_type="int8", num_workers=4, download_root=os.path.expanduser("~/.streamclips/models/whisper"))
def um(f):
    slug = f.split("__",1)[1].rsplit(".",1)[0]
    url = next((u for s,u in urls.items() if slug in s or s in slug), "")
    canal = url.split("/")[3] if url else "?"
    p = "clips/"+f
    subprocess.run(["ffmpeg","-v","error","-y","-ss","3","-i",p,"-frames:v","1","-vf","scale=-2:180","quadros/"+slug+".jpg"])
    raw = subprocess.run(["ffmpeg","-v","error","-i",p,"-ac","1","-ar","16000","-f","s16le","-"],capture_output=True).stdout
    a = np.frombuffer(raw,"<i2").astype(np.float32)/32768
    txt = " ".join(s.text.strip() for s in m.transcribe(a, language="pt", vad_filter=True, beam_size=1)[0])
    return {"arquivo": f, "slug": slug, "canal": canal, "url": url, "seg": round(len(a)/16000), "texto": txt}
with ThreadPoolExecutor(4) as ex:
    res = list(ex.map(um, sorted(os.listdir("clips"))))
json.dump(res, open("transcricoes.json","w"), ensure_ascii=False, indent=1)
print("ok", len(res))
