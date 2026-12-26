#!/bin/bash
# Instala a operação de cortes neste Mac. Pode rodar de novo sem problema.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")" && pwd)"
CORTES="$(dirname "$RAIZ")/Cortes"

falta=()
command -v ffmpeg  >/dev/null || falta+=(ffmpeg)
command -v deno    >/dev/null || falta+=(deno)      # o yt-dlp usa para baixar do YouTube
PY=""
for p in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$p" >/dev/null && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then PY="$p"; break; fi
done
[ -n "$PY" ] || falta+=(python@3.12)
if [ ${#falta[@]} -gt 0 ]; then
  command -v brew >/dev/null || { echo "Falta o Homebrew. Instale em https://brew.sh e rode de novo."; exit 1; }
  brew install "${falta[@]}"
  [ -n "$PY" ] || PY="$(brew --prefix)/bin/python3.12"
fi

[ -x "$RAIZ/.venv/bin/python" ] || "$PY" -m venv "$RAIZ/.venv"
"$RAIZ/.venv/bin/python" -m pip install -q -U pip
"$RAIZ/.venv/bin/python" -m pip install -q -U -r "$RAIZ/montagem/requirements.txt"

mkdir -p "$CORTES"/{imagens,videos}
[ -f "$RAIZ/.env" ] || { cp "$RAIZ/.env.example" "$RAIZ/.env"; chmod 600 "$RAIZ/.env"; }

"$RAIZ/.venv/bin/python" "$RAIZ/montagem/montar.py" --help >/dev/null
echo "Pronto. Programa em $RAIZ e vídeos em $CORTES"
grep -q '^APIFY_TOKEN=..*' "$RAIZ/.env" || echo "Falta colar a chave da Apify em $RAIZ/.env"
