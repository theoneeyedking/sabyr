"""Озвучка демо нейросетевым синтезатором Qwen3-TTS (Apache 2.0) на видеокарте. Запускается из pitch_tts.sh (ENGINE=qwen).

Голос диктора не копирует живого человека. Два способа его получить:
  * есть модель VoiceDesign — она создаёт голос по текстовому описанию (INSTRUCT);
  * её нет — образцом служит REF_AUDIO (pitch_tts.sh передаёт scripts/pitch_voice_ref.mp3 — прежнюю первую
    реплику демо, синтезированную Silero; её текст совпадает с REF_TEXT).
Затем модель Base читает этим голосом все реплики — так голос одинаковый во всех 21 дорожке.

    python pitch_tts_qwen.py <рабочая папка> <папка моделей>

DEVICE=cpu — синтез без видеокарты; PARTS_BASE=<parts.json> — дополнить прежние длительности (частичная озвучка).

Читает lines.tsv (имя<TAB>голос<TAB>текст), пишет wav/<имя>.wav и parts.json (длительность каждого предложения —
по ней демо подсвечивает слова в субтитрах), ref.wav — образец голоса.
"""
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel

work, models = Path(sys.argv[1]), Path(sys.argv[2])
SEED = int(os.environ.get("SEED", "7"))
# Нейросеть читает каждый раз чуть по-разному: TAKES дублей каждого предложения, остаётся тот, что распознаётся
# точнее (faster-whisper, если установлен; иначе — первый дубль)
TAKES = int(os.environ.get("TAKES", "3"))
# Описание голоса — по-английски: русские описания модель понимает хуже
INSTRUCT = os.environ.get("INSTRUCT", (
    "A warm, calm and confident male narrator in his thirties speaking native Russian. Clear diction, natural "
    "intonation, friendly documentary storytelling tone, moderate unhurried pace, gentle smile in the voice, "
    "no theatrical exaggeration, studio-quality recording."))
REF_TEXT = ("Здравствуйте! Это Сабыр. Он бережёт ваши деньги в тот момент, когда мошенник уговаривает "
            "перевести их самому.")
PAUSE = 0.28     # пауза между предложениями, с
DESIGN = models / "Qwen3-TTS-12Hz-1.7B-VoiceDesign"
CLONE = next((p for p in (models / "Qwen3-TTS-12Hz-1.7B-Base", models / "Qwen3-TTS-12Hz-0.6B-Base")
              if (p / "model.safetensors").exists()), None)


def clean(text: str) -> str:
    """Знаки ударения убираем — модель ставит ударения сама; кавычки и скобки ей не нужны."""
    text = unicodedata.normalize("NFC", text.replace("́", ""))
    text = re.sub(r"[«»\"()]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.findall(r"[^.!?…]+[.!?…]+[»\")]*\s*|[^.!?…]+$", text) if s.strip()]


# DEVICE=cpu — без видеокарты (например, драйвер NVIDIA не собран под новое ядро): в разы медленнее, но голос тот же
DEVICE = os.environ.get("DEVICE") or ("cuda:0" if torch.cuda.is_available() else "cpu")


def load(path: Path) -> Qwen3TTSModel:
    return Qwen3TTSModel.from_pretrained(str(path), device_map=DEVICE,
                                         dtype=torch.bfloat16 if DEVICE.startswith("cuda") else torch.float32)


lines = [ln.split("\t", 2) for ln in (work / "lines.tsv").read_text(encoding="utf-8").splitlines() if ln.strip()]
(work / "wav").mkdir(exist_ok=True)

torch.manual_seed(SEED)
design = None
try:
    design = load(DESIGN)
except Exception as error:  # модели нет или она скачана не до конца
    print(f"  VoiceDesign недоступна ({type(error).__name__}) — образец голоса из REF_AUDIO", flush=True)
if design is not None:
    ref, sr = design.generate_voice_design(text=REF_TEXT, instruct=INSTRUCT, language="Russian")
    sf.write(work / "ref.wav", ref[0], sr)
    print("  образец голоса: ref.wav (VoiceDesign)", flush=True)
else:
    src = os.environ.get("REF_AUDIO") or str(Path(__file__).with_name("pitch_voice_ref.mp3"))
    audio, sr = librosa.load(src, sr=24000, mono=True)
    sf.write(work / "ref.wav", audio, sr)
    REF_TEXT = os.environ.get("REF_TEXT", REF_TEXT)
    print(f"  образец голоса: {src}", flush=True)

if CLONE is None and design is None:
    sys.exit("Нет ни модели Base, ни VoiceDesign — см. подготовку в scripts/pitch_tts.sh")
if CLONE is not None:
    del design
    if DEVICE.startswith("cuda"):
        torch.cuda.empty_cache()
    model = load(CLONE)
    prompt = model.create_voice_clone_prompt(ref_audio=str(work / "ref.wav"), ref_text=REF_TEXT)

    def speak(batch: list[str], seed: int):
        torch.manual_seed(seed)
        return model.generate_voice_clone(text=batch, language=["Russian"] * len(batch), voice_clone_prompt=prompt)
else:
    print("  модели Base нет — все реплики читает VoiceDesign", flush=True)

    def speak(batch: list[str], seed: int):
        torch.manual_seed(seed)
        return design.generate_voice_design(text=batch, instruct=[INSTRUCT] * len(batch),
                                            language=["Russian"] * len(batch))

try:
    import difflib

    from faster_whisper import WhisperModel
    asr = WhisperModel(os.environ.get("ASR_MODEL", "base"), device="cpu", compute_type="int8") if TAKES > 1 else None
except Exception:  # нет faster-whisper или модели — берём первый дубль
    asr = None
    TAKES = 1


def words(t: str) -> list[str]:
    return re.sub(r"[^а-яё ]", " ", t.lower().replace("ё", "е")).split()


def score(audio: np.ndarray, sr: int, text: str) -> float:
    a16 = librosa.resample(np.asarray(audio, dtype=np.float32), orig_sr=sr, target_sr=16000)
    segs, _ = asr.transcribe(a16, language="ru", beam_size=5)
    return difflib.SequenceMatcher(None, words(text), words(" ".join(x.text for x in segs))).ratio()


parts = {}
for name, _voice, text in lines:
    batch = [clean(s) for s in sentences(text)]
    takes = [speak(batch, SEED + 1000 * t) for t in range(TAKES)]
    sr = takes[0][1]
    if asr is not None:
        best = [max(range(TAKES), key=lambda t: score(takes[t][0][i], sr, batch[i])) for i in range(len(batch))]
    else:
        best = [0] * len(batch)
    wavs = [takes[best[i]][0][i] for i in range(len(batch))]
    gap = np.zeros(int(sr * PAUSE), dtype=np.float32)
    chunks, lengths = [], []
    for n, w in enumerate(wavs):
        w = np.asarray(w, dtype=np.float32)
        if n < len(wavs) - 1:
            w = np.concatenate([w, gap])
        chunks.append(w)
        lengths.append(round(len(w) / sr, 2))
    audio = np.concatenate(chunks)
    peak = float(np.max(np.abs(audio))) or 1.0
    sf.write(work / "wav" / f"{name}.wav", audio * min(1.0, 0.95 / peak), sr)
    parts[name] = lengths
    print(" ", name, round(len(audio) / sr, 1), "с", flush=True)
# ONLY (частичная озвучка): длительности остальных реплик берутся из прежнего parts.json (PARTS_BASE)
base = Path(os.environ.get("PARTS_BASE", ""))
if os.environ.get("PARTS_BASE") and base.exists():
    parts = {**json.loads(base.read_text(encoding="utf-8")), **parts}
(work / "parts.json").write_text(json.dumps(parts, ensure_ascii=False))
