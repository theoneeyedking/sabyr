"""Длительности предложений для готовых дорожек (например, озвученных в ElevenLabs) — по самой записи.

Демо подсвечивает слова в субтитрах по длительности каждого предложения (parts.json). Синтезаторы из pitch_tts.sh
пишут её сами; для дорожек, сделанных вне скрипта, этот помощник распознаёт речь с метками времени слов
(faster-whisper) и находит границы предложений, сопоставляя распознанные слова с текстом реплики. Потом — `python scripts/pitch_voice.py`.

    ~/.cache/sabyr-tts/venv/bin/python scripts/pitch_parts_from_audio.py [ключ …]   # без ключей — все дорожки
"""
import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

import librosa
from faster_whisper import WhisperModel

ROOT = Path(__file__).resolve().parent.parent
VOICE = ROOT / "mobile" / "public" / "pitch" / "play" / "voice"
say = dict(line.split("\t", 1) for line in subprocess.run(
    [sys.executable, str(ROOT / "scripts" / "pitch_voice.py"), "--say"], capture_output=True, text=True,
    check=True).stdout.splitlines())
keys = sys.argv[1:] or sorted(say)
model = WhisperModel("base", device="cpu", compute_type="int8")
parts_file = VOICE / "parts.json"
parts = json.loads(parts_file.read_text(encoding="utf-8")) if parts_file.exists() else {}


def sentences(text: str) -> list[str]:
    return [s for s in re.findall(r"[^.!?…]+[.!?…]+[»\")]*\s*|[^.!?…]+$", text) if s.strip()]


def norm(word: str) -> str:
    return re.sub(r"[^а-яёa-z0-9]", "", word.replace("\u0301", "").lower().replace("ё", "е"))


for key in keys:
    audio, sr = librosa.load(VOICE / f"{key}.mp3", sr=16000, mono=True)
    total = len(audio) / sr
    sents = sentences(say[key])
    ref, starts = [], []          # слова текста реплики и индекс первого слова каждого предложения
    for s in sents:
        starts.append(len(ref))
        ref += [norm(w) for w in s.split() if norm(w)]
    segs, _ = model.transcribe(audio, language="ru", word_timestamps=True)
    words = [w for seg in segs for w in (seg.words or []) if norm(w.word)]
    hyp = [norm(w.word) for w in words]
    blocks = difflib.SequenceMatcher(None, ref, hyp, autojunk=False).get_matching_blocks()
    cuts = []
    for b in starts[1:]:
        # первое совпавшее слово текста не раньше начала предложения → его слово в записи
        j = next((m.b + max(0, b - m.a) for m in blocks if m.size and m.a + m.size > b), None)
        if j is None or not 0 < j < len(words):
            cuts.append(total * b / max(1, len(ref)))      # не нашли — пропорционально числу слов
        else:
            cuts.append((words[j - 1].end + words[j].start) / 2)
    edges = [0.0, *cuts, total]
    parts[key] = [round(float(edges[n + 1] - edges[n]), 2) for n in range(len(sents))]
    print(key, parts[key])
parts_file.write_text(json.dumps(parts, ensure_ascii=False))
