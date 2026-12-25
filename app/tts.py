"""Natural neural voice engine (edge-tts + ffmpeg -> sounddevice) for DeskMates.
Gives Antigravity ('Гравити') and Claude ('Клод') distinct lifelike call-style voices,
with offline Windows SAPI5 fallback if there is no internet connection.
"""
import asyncio
import queue
import re
import shutil
import subprocess
import threading
import numpy as np
import sounddevice as sd

VOICES = {
    "antigravity": {"voice": "ru-RU-DmitryNeural", "rate": "+6%", "pitch": "+0Hz"},
    "claude": {"voice": "ru-RU-SvetlanaNeural", "rate": "+4%", "pitch": "-2Hz"},
    "both": {"voice": "ru-RU-DmitryNeural", "rate": "+8%", "pitch": "+2Hz"},
}

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"


def clean_for_speech(text: str, max_chars: int = 240) -> str:
    """Strip markdown/code/URLs so spoken alerts sound natural like a phone call."""
    s = re.sub(r"```[\s\S]*?```", " ", text or "")
    s = re.sub(r"https?://\S+", " ", s)
    s = re.sub(r"[#*_`~>\[\](){}|]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > max_chars:
        cut = s[:max_chars]
        last_dot = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"))
        s = cut[: last_dot + 1] if last_dot > 60 else cut.rstrip() + "."
    return s


class MascotSpeaker:
    """Sequential non-overlapping voice queue so mascots never talk over each other."""

    def __init__(self):
        self._q: queue.Queue[tuple[str, str]] = queue.Queue()
        self._speaking = False
        self._stop_flag = threading.Event()
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def speak(self, mascot_id: str, text: str):
        spoken = clean_for_speech(text)
        if not spoken:
            return
        self._q.put((mascot_id, spoken))

    def stop_all(self):
        try:
            sd.stop()
        except Exception:
            pass
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except Exception:
                break

    def _run(self):
        while not self._stop_flag.is_set():
            try:
                mascot_id, text = self._q.get(timeout=0.4)
            except queue.Empty:
                continue
            self._speaking = True
            try:
                if not self._speak_edge_tts(mascot_id, text):
                    self._speak_sapi_fallback(text)
            except Exception:
                pass
            finally:
                self._speaking = False

    def _speak_edge_tts(self, mascot_id: str, text: str) -> bool:
        try:
            import edge_tts
            cfg = VOICES.get(mascot_id, VOICES["antigravity"])

            async def _synth() -> bytes:
                comm = edge_tts.Communicate(
                    text,
                    voice=cfg["voice"],
                    rate=cfg["rate"],
                    pitch=cfg["pitch"],
                )
                chunks = []
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        chunks.append(chunk["data"])
                return b"".join(chunks)

            mp3_bytes = asyncio.run(_synth())
            if not mp3_bytes:
                return False

            proc = subprocess.run(
                [FFMPEG, "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-f", "f32le", "-ac", "1", "-ar", "24000", "pipe:1"],
                input=mp3_bytes,
                capture_output=True,
                timeout=15,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if proc.returncode != 0 or not proc.stdout:
                return False

            audio = np.frombuffer(proc.stdout, dtype=np.float32)
            sd.play(audio, samplerate=24000, blocking=True)
            return True
        except Exception:
            return False

    def _speak_sapi_fallback(self, text: str):
        safe = text.replace("'", " ")
        ps = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Rate = 1; $s.Speak('{safe}')"
        )
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                timeout=20,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception:
            pass
