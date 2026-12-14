from __future__ import annotations

import importlib.util
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from app.backend.config import get_settings


def get_voice_status() -> dict[str, Any]:
    settings = get_settings()
    whisper_pkg = importlib.util.find_spec("faster_whisper") is not None
    piper_pkg = importlib.util.find_spec("piper") is not None
    piper_bin = shutil.which(settings.PIPER_BINARY_PATH) is not None

    whisper_model_ok = bool(settings.WHISPER_MODEL_PATH and Path(settings.WHISPER_MODEL_PATH).exists())
    piper_model_ok = bool(settings.PIPER_MODEL_PATH and Path(settings.PIPER_MODEL_PATH).exists())

    return {
        "stt_available": whisper_pkg and (whisper_model_ok or True),
        "stt_model_configured": whisper_model_ok,
        "tts_available": (piper_pkg or piper_bin) and piper_model_ok,
        "tts_binary_found": piper_bin or piper_pkg,
        "tts_model_configured": piper_model_ok,
        "message": (
            "Offline voice ready"
            if whisper_pkg and (piper_pkg or piper_bin) and piper_model_ok
            else "Optional offline voice weights not configured (install requirements-voice.txt & set WHISPER_MODEL_PATH/PIPER_MODEL_PATH)"
        ),
    }


def transcribe_audio_bytes(audio_bytes: bytes, suffix: str = ".wav") -> dict[str, Any]:
    settings = get_settings()
    if importlib.util.find_spec("faster_whisper") is None:
        raise RuntimeError("faster-whisper is not installed. Install requirements-voice.txt for offline STT.")

    from faster_whisper import WhisperModel  # type: ignore

    model_id = settings.WHISPER_MODEL_PATH.strip() or "base"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(audio_bytes)
        tmp.flush()
        model = WhisperModel(model_id, device="cpu", compute_type="int8")
        segments, info = model.transcribe(tmp.name)
        text = " ".join(seg.text.strip() for seg in segments).strip()
        return {"text": text, "language": info.language}


def synthesize_speech_bytes(text: str) -> bytes:
    settings = get_settings()
    if not settings.PIPER_MODEL_PATH or not Path(settings.PIPER_MODEL_PATH).exists():
        raise RuntimeError("PIPER_MODEL_PATH is not configured or file does not exist.")
    piper_bin = shutil.which(settings.PIPER_BINARY_PATH)
    if not piper_bin:
        raise RuntimeError("Piper binary not found in PATH.")

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        out_path = Path(tmp.name)
    try:
        proc = subprocess.run(
            [piper_bin, "--model", settings.PIPER_MODEL_PATH, "--output_file", str(out_path)],
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=20,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", errors="replace"))
        return out_path.read_bytes()
    finally:
        out_path.unlink(missing_ok=True)
