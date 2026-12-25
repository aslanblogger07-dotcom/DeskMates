"""Local voice engine (sounddevice + faster-whisper):
  1. Call Monitor Mode (default): monitors an active AI voice call in the background.
     - Automatically ends the call after 10 seconds of continuous silence.
     - Instantly detects the clear voice command 'Стоп' / 'Stop' to hang up.
     - Also detects 'Разрешаю' / 'Запрещаю' mid-call to click permission buttons hands-free!
  2. Dictation Mode (optional in right-click menu): records until silence (or 10s / 'Стоп')
     and transcribes with high-accuracy faster-whisper (large-v3-turbo on CUDA/CPU).
"""
import re
import threading
import numpy as np
import sounddevice as sd

RATE = 16000
BLOCK = 1600  # 0.1 s per block

CALL_SILENCE_STOP_BLOCKS = 100   # 10.0 s of silence ends the active call
DICTATION_SILENCE_BLOCKS = 100   # 10.0 s of silence ends dictation
MAX_WAIT_SPEECH_BLOCKS = 100     # 10.0 s max wait if user says nothing
MAX_RECORD_BLOCKS = 600          # 60.0 s hard cap for single dictation

INITIAL_PROMPT = (
    "Стоп, разрешаю, разрешить, запрещаю, отмена, подтверждаю, да, нет. "
    "Antigravity, Антигравити, Claude, Клод, создай новую сессию."
)

_STOP_CMD_RE = re.compile(
    r"^(стоп|stop|стопэ|стой|закончить|завершить|заверши|выключись|хватит|отбой)$",
    re.I,
)
_DISMISS_CMD_RE = re.compile(
    r"^(вс[её]|стоп|stop|закрой|закрыть|убери|понял|хватит|ок|окей|готово|close|done)$",
    re.I,
)


def is_dismiss_command(text: str) -> bool:
    """True when user says 'всё', 'стоп', 'закрой' to dismiss a result popup card."""
    cleaned = re.sub(r"[^\w\s]+", " ", (text or "").strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return False
    words = cleaned.split()
    if len(words) > 2:
        return False
    return bool(_DISMISS_CMD_RE.match(cleaned) or any(_DISMISS_CMD_RE.match(w) for w in words))

# Clear, high-precision wake-word patterns:
#   Both        -> "Маскоты" (parallel task to BOTH Antigravity & Claude)
#   Antigravity -> "Гравити" (also catches "грави", "gravity", "антигравити")
#   Claude      -> "Клод"    (also catches "клауд", "claude", "clawd", "клодик")
_WAKE_BOTH_RE = re.compile(
    r"\b(маскоты|маскот[ыа]?|москоты|маскотов|mascots|deskmates)\b",
    re.I,
)
_WAKE_ANTIGRAVITY_RE = re.compile(
    r"\b(гравити|грави|гравитац\w*|антигравити|gravity|gravi|antigravity)\b",
    re.I,
)
_WAKE_CLAUDE_RE = re.compile(
    r"\b(клод|клодик|клода|клоду|клауд|клауда|claude|clawd|clod|cloud)\b",
    re.I,
)


def parse_wake_word(text: str) -> tuple[str | None, str]:
    """Detect wake word ('Маскоты' -> both, 'Гравити' -> antigravity, 'Клод' -> claude)."""
    if not text:
        return None, ""
    m_both = _WAKE_BOTH_RE.search(text)
    if m_both:
        rem = text[m_both.end():].strip(" ,.!?—:-")
        return "both", rem
    m_ag = _WAKE_ANTIGRAVITY_RE.search(text)
    m_cl = _WAKE_CLAUDE_RE.search(text)
    if not m_ag and not m_cl:
        return None, ""
    if m_ag and (not m_cl or m_ag.start() <= m_cl.start()):
        rem = text[m_ag.end():].strip(" ,.!?—:-")
        return "antigravity", rem
    rem = text[m_cl.end():].strip(" ,.!?—:-")
    return "claude", rem


def is_stop_command(text: str) -> bool:
    """True when the user clearly says 'Стоп' / 'Stop' (short standalone command)."""
    cleaned = re.sub(r"[^\w\s]+", " ", (text or "").strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return False
    words = cleaned.split()
    if len(words) > 2:
        return False
    return bool(_STOP_CMD_RE.match(cleaned) or any(_STOP_CMD_RE.match(w) for w in words))


class VoiceEngine:
    def __init__(self, language: str = "ru", preload: bool = False):
        self.language = language  # 'ru' or 'auto'
        self.model_info = "ready (lazy)"
        self._model = None
        self._fast_model = None
        self._model_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._active = False
        if preload:
            threading.Thread(target=self._ensure_model, daemon=True).start()

    def _try_load(self, name: str, device: str, compute_type: str, local_only: bool):
        from faster_whisper import WhisperModel
        m = WhisperModel(
            name,
            device=device,
            compute_type=compute_type,
            cpu_threads=6,
            local_files_only=local_only,
        )
        if device == "cuda":
            segs, _ = m.transcribe(np.zeros(RATE // 2, dtype=np.float32), beam_size=1)
            list(segs)
        return m

    def _ensure_fast_model(self):
        """Lightweight local model for fast mid-call 'Стоп' / 'Разрешаю' command detection."""
        with self._model_lock:
            if self._fast_model is not None:
                return self._fast_model
            if self._model is not None:
                return self._model
            for name in ("small", "base"):
                try:
                    self._fast_model = self._try_load(name, "cpu", "int8", True)
                    return self._fast_model
                except Exception:
                    continue
            return self._ensure_model_unlocked()

    def _ensure_model_unlocked(self):
        if self._model is not None:
            return self._model

        has_cuda = False
        try:
            import ctranslate2
            has_cuda = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            pass

        candidates = []
        if has_cuda:
            candidates.append(("large-v3-turbo", "cuda", "int8_float16", False))
            candidates.append(("medium", "cuda", "int8_float16", False))
        candidates.append(("large-v3-turbo", "cpu", "int8", False))
        candidates.append(("medium", "cpu", "int8", False))
        candidates.append(("small", "cpu", "int8", True))

        for name, dev, ctype, local_only in candidates:
            try:
                self._model = self._try_load(name, dev, ctype, local_only)
                self.model_info = f"{name} ({dev})"
                return self._model
            except Exception:
                continue

        raise RuntimeError("Не удалось загрузить модель Whisper")

    def _ensure_model(self):
        with self._model_lock:
            return self._ensure_model_unlocked()

    @property
    def is_recording(self) -> bool:
        return self._active

    def stop(self):
        self._stop_event.set()

    def _quick_transcribe(self, audio: np.ndarray) -> str:
        model = self._ensure_fast_model()
        peak = float(np.abs(audio).max())
        if peak > 1e-4:
            audio = (audio / peak) * 0.9
        lang = None if self.language == "auto" else self.language
        segs, _ = model.transcribe(
            audio,
            language=lang,
            beam_size=1,
            initial_prompt="Гравити, Клод, стоп, разрешаю, запрещаю.",
            condition_on_previous_text=False,
            temperature=0.0,
            without_timestamps=True,
        )
        return " ".join(s.text.strip() for s in segs if s.text.strip()).strip()

    def run_wake_word_loop(self, stop_event: threading.Event, is_enabled, is_busy, on_wake, has_open_popup=None, on_dismiss=None):
        """Low-overhead passive wake-word listener for 'Гравити' and 'Клод'.
        Also listens for 'всё' / 'стоп' to close open result popups hands-free.
        """
        import time as _time
        while not stop_event.is_set():
            if not is_enabled() or is_busy():
                stop_event.wait(0.35)
                continue
            noise_floor = 0.006
            buf = []
            prev = np.zeros(BLOCK, np.float32)
            quiet = 0
            try:
                with sd.InputStream(
                    samplerate=RATE,
                    channels=1,
                    dtype="float32",
                    blocksize=BLOCK,
                    latency=1.5,
                ) as stream:
                    while not stop_event.is_set() and is_enabled() and not is_busy():
                        chunk, _ = stream.read(BLOCK)
                        mono = chunk[:, 0].copy()
                        rms = float(np.sqrt(np.mean(mono * mono)))
                        loud = rms > max(noise_floor * 3.0, 0.012)
                        if not loud and not buf:
                            noise_floor = 0.95 * noise_floor + 0.05 * rms
                            prev = mono
                            continue
                        if not buf:
                            buf = [prev]
                        buf.append(mono)
                        quiet = 0 if loud else quiet + 1
                        done = quiet >= 4 or len(buf) >= 35
                        if not done and len(buf) % 8 != 0:
                            continue
                        try:
                            phrase_np = np.concatenate(buf)
                            txt = self._quick_transcribe(phrase_np)
                        except Exception:
                            phrase_np = mono
                            txt = ""
                        # Close open result popup on 'всё' / 'стоп' / 'закрой'
                        if has_open_popup and on_dismiss and has_open_popup() and is_dismiss_command(txt):
                            buf, quiet = [], 0
                            on_dismiss()
                            _time.sleep(0.4)
                            continue
                        target, remainder = parse_wake_word(txt)
                        if done or target:
                            buf, quiet = [], 0
                        if target:
                            try:
                                import speaker_id
                                is_owner, score = speaker_id.verify_owner(phrase_np)
                            except Exception:
                                is_owner, score = True, 1.0
                            if is_owner:
                                on_wake(target, remainder)
                                _time.sleep(0.6)
                                break
            except Exception:
                stop_event.wait(2.5)

    def monitor_call_until_stop(self, on_permission=None, on_silence_tick=None) -> str:
        """Passively watch microphone during an active AI voice call.
        Returns reason: 'manual' | 'stop_word' | 'silence_10s'
        """
        self._stop_event.clear()
        self._active = True
        noise_floor = 0.006
        quiet_blocks = 0
        utterance = []
        ut_quiet = 0
        reason = "manual"

        try:
            with sd.InputStream(
                samplerate=RATE,
                channels=1,
                dtype="float32",
                blocksize=BLOCK,
            ) as stream:
                i = 0
                while not self._stop_event.is_set():
                    chunk, _ = stream.read(BLOCK)
                    mono = chunk[:, 0].copy()
                    rms = float(np.sqrt(np.mean(mono * mono)))
                    i += 1

                    if i <= 3:
                        noise_floor = 0.7 * noise_floor + 0.3 * rms
                        continue

                    threshold = max(noise_floor * 2.8, 0.012)
                    is_loud = rms > threshold

                    if is_loud:
                        quiet_blocks = 0
                        ut_quiet = 0
                        utterance.append(mono)
                        if len(utterance) > 35:  # cap chunk to 3.5s for command sniffing
                            utterance.pop(0)
                    else:
                        quiet_blocks += 1
                        if not utterance:
                            noise_floor = 0.96 * noise_floor + 0.04 * rms
                        else:
                            utterance.append(mono)
                            ut_quiet += 1
                            # Short phrase ended (0.4s pause) -> check if it was 'Стоп' or 'Разрешаю'
                            if ut_quiet >= 4:
                                if 3 <= len(utterance) <= 22:
                                    phrase_audio = np.concatenate(utterance)
                                    try:
                                        txt = self._quick_transcribe(phrase_audio)
                                    except Exception:
                                        txt = ""
                                    if is_stop_command(txt):
                                        reason = "stop_word"
                                        break
                                    if on_permission and txt:
                                        on_permission(txt)
                                utterance = []
                                ut_quiet = 0

                        if on_silence_tick and quiet_blocks % 10 == 0 and quiet_blocks >= 50:
                            try:
                                on_silence_tick(quiet_blocks // 10)
                            except Exception:
                                pass

                        if quiet_blocks >= CALL_SILENCE_STOP_BLOCKS:
                            reason = "silence_10s"
                            break
        finally:
            self._active = False

        return reason

    def record_until_silence(self, on_level=None) -> np.ndarray | None:
        self._stop_event.clear()
        self._active = True
        frames = []
        heard_speech = False
        quiet_blocks = 0
        noise_floor = 0.006

        try:
            with sd.InputStream(
                samplerate=RATE,
                channels=1,
                dtype="float32",
                blocksize=BLOCK,
            ) as stream:
                for i in range(MAX_RECORD_BLOCKS):
                    if self._stop_event.is_set():
                        break
                    chunk, _ = stream.read(BLOCK)
                    mono = chunk[:, 0].copy()
                    rms = float(np.sqrt(np.mean(mono * mono)))
                    if on_level:
                        try:
                            on_level(rms)
                        except Exception:
                            pass

                    if i < 3 and not heard_speech:
                        noise_floor = 0.7 * noise_floor + 0.3 * rms
                        frames.append(mono)
                        continue

                    threshold = max(noise_floor * 2.6, 0.011)
                    is_loud = rms > threshold

                    if is_loud:
                        heard_speech = True
                        quiet_blocks = 0
                        frames.append(mono)
                    else:
                        if not heard_speech:
                            noise_floor = 0.92 * noise_floor + 0.08 * rms
                            frames.append(mono)
                            if len(frames) > 5:
                                frames.pop(0)
                            if i >= MAX_WAIT_SPEECH_BLOCKS:
                                return None
                        else:
                            frames.append(mono)
                            quiet_blocks += 1
                            if quiet_blocks >= DICTATION_SILENCE_BLOCKS:
                                break
        finally:
            self._active = False

        if not heard_speech or not frames:
            return None
        return np.concatenate(frames)

    def transcribe(self, audio: np.ndarray) -> str:
        model = self._ensure_model()
        peak = float(np.abs(audio).max())
        if peak > 1e-4:
            audio = (audio / peak) * 0.92
        lang = None if self.language == "auto" else self.language
        segments, _ = model.transcribe(
            audio,
            language=lang,
            beam_size=5,
            best_of=5,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 400},
            initial_prompt=INITIAL_PROMPT,
            condition_on_previous_text=False,
            temperature=0.0,
            without_timestamps=True,
        )
        return " ".join(s.text.strip() for s in segments if s.text.strip()).strip()
