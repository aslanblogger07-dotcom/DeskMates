"""Lightweight offline speaker verification (owner voiceprint) using pure NumPy.
Extracts active-speech MFCC mean/std + pitch (F0) statistics to build a compact
voiceprint in `owner_voice.json` (gitignored). Verifies wake-word audio in <5 ms
so DeskMates responds ONLY to the owner's voice and ignores strangers or videos.
"""
import json
import pathlib
import numpy as np

APP_DIR = pathlib.Path(__file__).resolve().parent
PROFILE_PATH = APP_DIR / "owner_voice.json"

RATE = 16000
N_FFT = 512
HOP = 160
N_MELS = 26
N_MFCC = 18


def _hz_to_mel(hz: float) -> float:
    return 2595.0 * np.log10(1.0 + hz / 700.0)


def _mel_to_hz(mel: np.ndarray) -> np.ndarray:
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def _mel_filterbank() -> np.ndarray:
    low_mel = _hz_to_mel(80.0)
    high_mel = _hz_to_mel(RATE / 2.0)
    mels = np.linspace(low_mel, high_mel, N_MELS + 2)
    hz = _mel_to_hz(mels)
    bins = np.floor((N_FFT + 1) * hz / RATE).astype(int)
    fb = np.zeros((N_MELS, N_FFT // 2 + 1), dtype=np.float32)
    for m in range(1, N_MELS + 1):
        left, center, right = bins[m - 1], bins[m], bins[m + 1]
        if center > left:
            fb[m - 1, left:center] = (np.arange(left, center) - left) / (center - left)
        if right > center:
            fb[m - 1, center:right] = (right - np.arange(center, right)) / (right - center)
    return fb


_MEL_FB = _mel_filterbank()
_DCT_BASIS = np.cos(
    np.pi / N_MELS * (np.arange(N_MELS) + 0.5)[None, :] * np.arange(N_MFCC)[:, None]
).astype(np.float32)
_WINDOW = np.hanning(N_FFT).astype(np.float32)


def _estimate_f0_hz(frame: np.ndarray) -> float | None:
    """Simple autocorrelation pitch estimator in human vocal range (75..340 Hz)."""
    x = frame - np.mean(frame)
    energy = float(np.dot(x, x))
    if energy < 1e-6:
        return None
    corr = np.correlate(x, x, mode="full")[len(x) - 1:]
    min_lag = RATE // 340
    max_lag = min(len(corr) - 1, RATE // 75)
    if max_lag <= min_lag:
        return None
    seg = corr[min_lag:max_lag]
    best = int(np.argmax(seg))
    if seg[best] / energy < 0.35:
        return None
    return RATE / float(min_lag + best)


def extract_voice_embedding(audio: np.ndarray) -> dict | None:
    """Return normalized spectral + pitch voiceprint dict from 16kHz float32 audio."""
    if audio is None or len(audio) < N_FFT * 4:
        return None
    x = np.asarray(audio, dtype=np.float32).flatten()
    peak = float(np.max(np.abs(x)))
    if peak < 1e-4:
        return None
    x = x / peak
    # Pre-emphasis emphasizes vocal tract formants
    x = np.append(x[0], x[1:] - 0.97 * x[:-1])

    n_frames = 1 + (len(x) - N_FFT) // HOP
    if n_frames < 5:
        return None

    mfccs = []
    f0s = []
    energies = []
    frames = []
    for i in range(n_frames):
        fr = x[i * HOP: i * HOP + N_FFT]
        e = float(np.mean(fr * fr))
        energies.append(e)
        frames.append(fr)

    e_thr = max(float(np.percentile(energies, 55)) * 0.45, 1e-5)
    for fr, e in zip(frames, energies):
        if e < e_thr:
            continue
        spec = np.abs(np.fft.rfft(fr * _WINDOW)) ** 2
        mel_e = np.maximum(np.dot(_MEL_FB, spec), 1e-10)
        mfcc = np.dot(_DCT_BASIS, np.log(mel_e))
        # Drop c0 (pure loudness) so mic distance doesn't skew matching
        mfccs.append(mfcc[1:])
        f0 = _estimate_f0_hz(fr)
        if f0 is not None:
            f0s.append(f0)

    if len(mfccs) < 6:
        return None

    mat = np.vstack(mfccs)
    mean_v = np.mean(mat, axis=0)
    std_v = np.std(mat, axis=0)
    vec = np.concatenate([mean_v, std_v * 0.5]).astype(np.float32)
    norm = float(np.linalg.norm(vec))
    if norm < 1e-6:
        return None
    vec = vec / norm

    return {
        "vec": vec.tolist(),
        "f0_median": float(np.median(f0s)) if f0s else 0.0,
        "frames": int(len(mfccs)),
    }


def save_owner_profile(samples: list[np.ndarray], threshold: float = 0.78) -> dict:
    """Build and save owner voiceprint from 2-5 calibration speech samples."""
    embs = [extract_voice_embedding(s) for s in samples]
    embs = [e for e in embs if e is not None]
    if not embs:
        raise ValueError("Не удалось извлечь голос — говорите чуть громче")

    vecs = np.array([e["vec"] for e in embs], dtype=np.float32)
    centroid = np.mean(vecs, axis=0)
    centroid = centroid / max(float(np.linalg.norm(centroid)), 1e-6)
    f0s = [e["f0_median"] for e in embs if e["f0_median"] > 0]
    f0_med = float(np.median(f0s)) if f0s else 0.0

    # Self-consistency scores to calibrate safe threshold
    self_sims = [float(np.dot(v, centroid)) for v in vecs]
    auto_thr = max(0.70, min(threshold, min(self_sims) - 0.08))

    profile = {
        "centroid": centroid.tolist(),
        "samples": vecs.tolist(),
        "f0_median": f0_med,
        "threshold": round(auto_thr, 3),
        "sample_count": len(embs),
    }
    PROFILE_PATH.write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return profile


def load_owner_profile() -> dict | None:
    if not PROFILE_PATH.exists():
        return None
    try:
        return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return None


def clear_owner_profile():
    if PROFILE_PATH.exists():
        PROFILE_PATH.unlink()


def verify_owner(audio: np.ndarray, profile: dict | None = None) -> tuple[bool, float]:
    """Compare audio against stored owner voiceprint.
    If no profile is calibrated yet, returns (True, 1.0) so wake word still works out of the box.
    """
    prof = profile if profile is not None else load_owner_profile()
    if not prof:
        return True, 1.0

    emb = extract_voice_embedding(audio)
    if emb is None:
        return False, 0.0

    v = np.asarray(emb["vec"], dtype=np.float32)
    centroid = np.asarray(prof["centroid"], dtype=np.float32)
    sim_c = float(np.dot(v, centroid))

    sample_sims = [float(np.dot(v, np.asarray(s, dtype=np.float32))) for s in prof.get("samples", [])]
    best_s = max(sample_sims) if sample_sims else sim_c
    score = 0.65 * sim_c + 0.35 * best_s

    # Gentle pitch consistency check (penalize very distant pitch like opposite voice/cartoon)
    ref_f0 = float(prof.get("f0_median", 0.0))
    cur_f0 = float(emb.get("f0_median", 0.0))
    if ref_f0 > 0 and cur_f0 > 0:
        ratio = max(ref_f0, cur_f0) / min(ref_f0, cur_f0)
        if ratio > 1.55:
            score -= 0.14

    thr = float(prof.get("threshold", 0.78))
    return score >= thr, round(score, 3)
