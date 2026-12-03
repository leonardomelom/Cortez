#!/usr/bin/env bash
# Instala a voz pt-BR grátis e local (Piper, voz "Cadu") usada nos vídeos de curiosidade.
set -euo pipefail
D="${FABRICA_TTS:-$HOME/.fabrica-tts}"
mkdir -p "$D/vozes"
if command -v uv >/dev/null; then
  [ -x "$D/venv/bin/python" ] || uv venv -q --python 3.12 "$D/venv"
  uv pip install -q --python "$D/venv/bin/python" piper-tts
else
  [ -x "$D/venv/bin/python" ] || python3 -m venv "$D/venv"
  "$D/venv/bin/pip" install -q piper-tts
fi
for ext in onnx onnx.json; do
  curl -sSL --fail -o "$D/vozes/pt_BR-cadu-medium.$ext" \
    "https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/cadu/medium/pt_BR-cadu-medium.$ext"
done
echo "voz instalada em $D"
