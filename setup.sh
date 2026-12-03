#!/usr/bin/env bash
# Prepara a Fábrica de Cortes no Mac. Pode rodar de novo sem problema.
set -euo pipefail
cd "$(dirname "$0")"

SKILL="$HOME/.claude/skills/stream-clips"
ZIP="$HOME/Downloads/GTA 6 (Free Clipping Skill).zip"

echo "== 1/4 ferramentas"
command -v brew >/dev/null || { echo "Instale o Homebrew: https://brew.sh"; exit 1; }
for f in ffmpeg deno; do
  command -v "$f" >/dev/null || brew install "$f"
done
command -v claude >/dev/null || echo "  ! instale o Claude Code e faça login (o app usa 'claude -p' para escolher os momentos)"

echo "== 2/4 skill stream-clips"
if [ ! -f "$SKILL/SKILL.md" ]; then
  [ -f "$ZIP" ] || { echo "Não achei $SKILL nem o zip em $ZIP"; exit 1; }
  mkdir -p "$HOME/.claude/skills"
  unzip -q -o "$ZIP" -d "$HOME/.claude/skills/"
fi
python3 "$SKILL/scripts/streamclips.py" setup

echo "== 3/4 ambiente do app"
if command -v uv >/dev/null; then
  [ -x .venv/bin/python ] || uv venv -q --python 3.12 .venv || uv venv -q .venv
  uv pip install -q --python .venv/bin/python -r requirements.txt
else
  [ -x .venv/bin/python ] || python3 -m venv .venv
  .venv/bin/pip install -q -U pip
  .venv/bin/pip install -q -r requirements.txt
fi

echo "== 4/4 configuração"
[ -f config.toml ] || cp config.example.toml config.toml
if [ ! -f .env ]; then cp .env.example .env; chmod 600 .env; fi

cat <<'FIM'

Pronto. Agora:
  1. gere o token do Instagram (README, seção "Instagram") e cole no .env
  2. edite config.toml  (conta_esperada + streamers com permissao = true)
  3. .venv/bin/python -m fabrica conta
  4. .venv/bin/python -m fabrica testar
  5. .venv/bin/python -m fabrica rodar --simular
  6. .venv/bin/python -m fabrica instalar-agendador
FIM
