"""faster-whisper transcription helpers (M4)."""
from __future__ import annotations
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)
DEFAULT_MODEL = "base"
MODEL_CANDIDATES = ("base", "tiny", "small")
_model_cache: dict[str, Any] = {}

# Set by the transcribe stage: where models live, and callbacks for live status.
MODELS_DIR: Path | None = None
_status_cb: Callable[[str, float], None] | None = None
_cancel_cb: Callable[[], bool] | None = None


def configure(models_dir, status_cb=None, cancel_cb=None) -> None:
    global MODELS_DIR, _status_cb, _cancel_cb
    MODELS_DIR = Path(models_dir) if models_dir else None
    _status_cb, _cancel_cb = status_cb, cancel_cb


def _ensure_local(size: str) -> str:
    """Return a local folder for the model, downloading it (with progress) if needed."""
    import sys
    # 1) Model shipped inside the installer (no download needed).
    for root in (getattr(sys, "_MEIPASS", None), Path(__file__).resolve().parents[2]):
        if root:
            bundled = Path(root) / "models" / size
            if (bundled / "model.bin").is_file():
                return str(bundled)
    if MODELS_DIR is None:
        return size
    target = MODELS_DIR / size
    if (target / "model.bin").is_file():
        return str(target)
    os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "30")
    from huggingface_hub import snapshot_download
    from tqdm.auto import tqdm

    class _Bar(tqdm):
        def update(self, n=1):
            r = super().update(n)
            if _cancel_cb and _cancel_cb():
                raise RuntimeError("cancelled")
            if self.unit == "B" and self.total and self.total > 5_000_000 and _status_cb:
                _status_cb(f"Downloading speech model ({size})", self.n / self.total)
            return r

    if _status_cb:
        _status_cb(f"Downloading speech model ({size})", 0.0)
    target.mkdir(parents=True, exist_ok=True)
    try:
        snapshot_download(f"Systran/faster-whisper-{size}", local_dir=str(target), tqdm_class=_Bar)
    except Exception as exc:
        raise RuntimeError(
            f"Could not download the speech model '{size}'. Check your internet connection. ({exc})"
        ) from exc
    return str(target)

@dataclass
class Word:
    start_ms: int
    end_ms: int
    word: str
    probability: float | None = None

@dataclass
class Segment:
    start_ms: int
    end_ms: int
    text: str
    avg_logprob: float | None = None
    no_speech_prob: float | None = None
    words: list[Word] = field(default_factory=list)

@dataclass
class TranscriptResult:
    language: str | None
    language_prob: float | None
    segments: list[Segment]
    full_text: str
    duration_ms: int
    model: str

def _detect_device() -> str:
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        pass
    return "cpu"

def get_whisper_model(model_size: str = DEFAULT_MODEL, device: str | None = None):
    key = f"{model_size}:{device or 'auto'}"
    if key in _model_cache:
        return _model_cache[key]
    from faster_whisper import WhisperModel
    device = device or _detect_device()
    compute_type = "float16" if device == "cuda" else "int8"
    last_err = None
    for candidate in (model_size, *MODEL_CANDIDATES):
        try:
            logger.info("Loading whisper model=%s device=%s", candidate, device)
            if _status_cb:
                _status_cb("Loading speech model", 0.0)
            model = WhisperModel(_ensure_local(candidate), device=device, compute_type=compute_type,
                                  cpu_threads=os.cpu_count() or 4)
            _model_cache[key] = model
            return model
        except Exception as exc:
            last_err = exc
            if device == "cuda":
                try:
                    model = WhisperModel(candidate, device="cpu", compute_type="int8")
                    _model_cache[key] = model
                    return model
                except Exception as exc2:
                    last_err = exc2
    raise RuntimeError(f"Could not load Whisper model: {last_err}")

def transcribe_audio(audio_path: Path, *, model_size: str = DEFAULT_MODEL, language: str | None = None,
                     offset_ms: int = 0, cancel_check: Callable[[], bool] | None = None,
                     on_progress: Callable[[float], None] | None = None) -> TranscriptResult:
    audio_path = Path(audio_path)
    if not audio_path.is_file():
        raise FileNotFoundError(f"Audio not found: {audio_path}")
    model = get_whisper_model(model_size)
    segments_gen, info = model.transcribe(str(audio_path), language=language, word_timestamps=True, vad_filter=True,
                                              beam_size=1, condition_on_previous_text=False)
    total_s = float(getattr(info, "duration", 0) or 0)
    segments, texts, max_end = [], [], 0
    for seg in segments_gen:
        if cancel_check and cancel_check():
            break
        if on_progress and total_s > 0:
            on_progress(min(1.0, seg.end / total_s))
        start_ms = int(round(seg.start * 1000)) + offset_ms
        end_ms = int(round(seg.end * 1000)) + offset_ms
        words = []
        if seg.words:
            for w in seg.words:
                w_start = int(round(w.start * 1000)) + offset_ms
                w_end = int(round(w.end * 1000)) + offset_ms
                words.append(Word(start_ms=w_start, end_ms=w_end, word=w.word, probability=getattr(w, "probability", None)))
                max_end = max(max_end, w_end)
        max_end = max(max_end, end_ms)
        text = (seg.text or "").strip()
        if text:
            texts.append(text)
        segments.append(Segment(start_ms=start_ms, end_ms=end_ms, text=text,
            avg_logprob=getattr(seg, "avg_logprob", None), no_speech_prob=getattr(seg, "no_speech_prob", None), words=words))
    return TranscriptResult(language=getattr(info, "language", None), language_prob=getattr(info, "language_probability", None),
        segments=segments, full_text=" ".join(texts), duration_ms=max_end - offset_ms if max_end > offset_ms else 0, model=model_size)

def merge_chunk_results(results: list[tuple[int, TranscriptResult]], *, overlap_ms: int = 2000) -> TranscriptResult:
    if not results:
        return TranscriptResult(None, None, [], "", 0, DEFAULT_MODEL)
    results = sorted(results, key=lambda x: x[0])
    language, language_prob, model = results[0][1].language, results[0][1].language_prob, results[0][1].model
    all_segments, last_end = [], -1
    for offset_ms, tr in results:
        for seg in tr.segments:
            if seg.end_ms <= last_end:
                continue
            if seg.start_ms < last_end and seg.words:
                kept = [w for w in seg.words if w.start_ms >= last_end - 50]
                if not kept:
                    continue
                seg = Segment(start_ms=kept[0].start_ms, end_ms=seg.end_ms, text="".join(w.word for w in kept).strip(),
                    avg_logprob=seg.avg_logprob, no_speech_prob=seg.no_speech_prob, words=kept)
            all_segments.append(seg)
            last_end = max(last_end, seg.end_ms)
    return TranscriptResult(language, language_prob, all_segments, " ".join(s.text for s in all_segments if s.text),
        max((s.end_ms for s in all_segments), default=0), model)
