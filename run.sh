#!/usr/bin/env bash
# intelscraperstudio launcher for macOS / Linux.
set -euo pipefail
cd "$(dirname "$0")"
command -v ffmpeg >/dev/null || { echo "FFmpeg is required (macOS: brew install ffmpeg)."; exit 1; }
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting things up..."
  python3 -m venv .venv
fi
export ISS_LAUNCHER=1  # tells the app that this script starts it again when Restart is pressed
again=""
while :; do
  .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt
  # Content search is optional: skip it where its packages don't exist for this Python yet.
  .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements-search.txt >/dev/null 2>&1 \
    || echo "Note: content search is not available for this Python version. Everything else works."
  # The offline voice for voiceovers is optional too.
  .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements-voice.txt >/dev/null 2>&1 || true
  # So is listening for speech (A-roll and B-roll).
  .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements-speech.txt >/dev/null 2>&1 || true
  # And uploading stock exports by SFTP, which stays off until you switch it on.
  .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements-upload.txt >/dev/null 2>&1 || true
  code=0
  PYTHONPATH="$PWD/engine" .venv/bin/python -m iss serve "$@" $again || code=$?
  [ "$code" -eq 3 ] || exit "$code"   # 3 = Restart was pressed in the app
  echo "Restarting..."
  again="--no-browser"
done
