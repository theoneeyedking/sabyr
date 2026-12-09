#!/usr/bin/env bash
# Голоса для кнопки «Прослушать» (флаг assistant_voice): скачиваются один раз, нужен интернет (~190 МБ).
#   kk_KZ-issai-high   — казахский, набор ISSAI KazakhTTS, CC BY 4.0
#   ru_RU-dmitri-medium — русский, OHF-Voice voice-datasets, CC0
# После этого: docker compose --profile voice up -d --build tts   (или make voice-up)
set -euo pipefail
DIR="${TTS_VOICES_DIR:-$HOME/.cache/sabyr-piper}"
BASE="https://huggingface.co/rhasspy/piper-voices/resolve/main"
mkdir -p "$DIR"
for f in kk/kk_KZ/issai/high/kk_KZ-issai-high ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium; do
  for ext in onnx onnx.json; do
    out="$DIR/$(basename "$f").$ext"
    [ -s "$out" ] || { echo "↓ $(basename "$out")"; curl -fSL --retry 3 -o "$out.part" "$BASE/$f.$ext" && mv "$out.part" "$out"; }
  done
done
echo "✓ Голоса на месте: $DIR"
