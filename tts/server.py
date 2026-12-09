"""Сервис речи стенда: текст → mp3. Piper (открытые голоса, без интернета), казахский и русский.

  GET  /health             — 200, если оба голоса на месте
  POST /speak {text, lang} — audio/mpeg; lang: kz | ru

Доступен только внутри сети docker compose: наружу порт не публикуется, обращается к нему backend.
Голоса лежат в /voices (скачивает scripts/tts_voices.sh), путь и диктор — в VOICES ниже.
"""
import io
import json
import os
import subprocess
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from piper_tts import PiperVoice, SynthesisConfig

DIR = os.environ.get("VOICES_DIR", "/voices")
VOICES = {
    "kz": {"file": os.environ.get("VOICE_KZ", "kk_KZ-issai-high.onnx"), "speaker": int(os.environ.get("SPEAKER_KZ", "0"))},
    "ru": {"file": os.environ.get("VOICE_RU", "ru_RU-dmitri-medium.onnx"), "speaker": None},
}
MAX_CHARS = 800
_loaded: dict[str, PiperVoice] = {}
_lock = threading.Lock()      # модель не рассчитана на параллельный синтез; реплики короткие — очередь не мешает


def voice(lang: str) -> PiperVoice:
    if lang not in _loaded:
        _loaded[lang] = PiperVoice.load(os.path.join(DIR, VOICES[lang]["file"]))
    return _loaded[lang]


def speak(text: str, lang: str) -> bytes:
    with _lock:
        v = voice(lang)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            speaker = VOICES[lang]["speaker"]
            # чуть медленнее обычного: слушает пожилой человек
            v.synthesize_wav(text, wav, syn_config=SynthesisConfig(speaker_id=speaker, length_scale=1.08))
    mp3 = subprocess.run(["lame", "--quiet", "-m", "m", "-b", "48", "-", "-"], input=buf.getvalue(),
                         capture_output=True, check=True, timeout=30)
    return mp3.stdout


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: bytes, mime: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        ok = all(os.path.exists(os.path.join(DIR, v["file"])) for v in VOICES.values())
        self._send(200 if ok and self.path == "/health" else 503 if self.path == "/health" else 404,
                   json.dumps({"ok": ok, "voices": {k: v["file"] for k, v in VOICES.items()}}).encode())

    def do_POST(self):
        if self.path != "/speak":
            return self._send(404, b"{}")
        try:
            data = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 20000)))
            text, lang = str(data["text"]).strip()[:MAX_CHARS], data.get("lang")
            if not text or lang not in VOICES:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return self._send(400, b'{"error":"text, lang: kz|ru"}')
        try:
            self._send(200, speak(text, lang), "audio/mpeg")
        except Exception as e:  # noqa: BLE001 — сервис не должен падать из-за одной реплики
            self._send(500, json.dumps({"error": type(e).__name__}).encode())

    def log_message(self, fmt, *args):   # тексты реплик в журнал не пишем
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8010), Handler).serve_forever()
