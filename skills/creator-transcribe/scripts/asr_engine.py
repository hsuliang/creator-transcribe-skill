"""Cross-platform ASR engine (MLX-Whisper on Apple Silicon, Faster-Whisper on Windows/Linux/Intel Mac)."""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from subtitles import friendly_exports

MLX_MODEL_MAP = {
    "large-v3": "mlx-community/whisper-large-v3-mlx",
    "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
    "medium": "mlx-community/whisper-medium-mlx",
    "small": "mlx-community/whisper-small-mlx",
}

FASTER_MODEL_MAP = {
    "large-v3": "large-v3",
    "large-v3-turbo": "Systran/faster-whisper-large-v3-turbo",
    "medium": "medium",
    "small": "small",
    "base": "base",
}

_WIN_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def is_apple_silicon() -> bool:
    return platform.system() == "Darwin" and platform.machine().lower() in ("arm64", "aarch64")


def ensure_media_bins_on_path() -> None:
    """Ensure Homebrew (macOS), current venv bin/Scripts, and imageio-ffmpeg dir are on PATH."""
    cur_parts = os.environ.get("PATH", "").split(os.pathsep) if os.environ.get("PATH") else []
    extras: list[str] = []

    venv_bin = str(Path(sys.executable).resolve().parent)
    extras.append(venv_bin)

    if platform.system() == "Darwin":
        for hb in ("/opt/homebrew/bin", "/usr/local/bin"):
            if Path(hb).is_dir():
                extras.append(hb)

    try:
        import imageio_ffmpeg

        ff_exe = imageio_ffmpeg.get_ffmpeg_exe()
        if ff_exe and Path(ff_exe).is_file():
            extras.append(str(Path(ff_exe).resolve().parent))
    except Exception:
        pass

    merged = []
    for item in extras + cur_parts:
        if item and item not in merged:
            merged.append(item)
    os.environ["PATH"] = os.pathsep.join(merged)


def find_bin(name: str, required: bool = True) -> str | None:
    """Locate a CLI binary on PATH, venv bin/Scripts, Homebrew, or imageio-ffmpeg fallback."""
    ensure_media_bins_on_path()
    found = shutil.which(name)
    if found:
        return found

    if name == "ffmpeg":
        try:
            import imageio_ffmpeg

            ff_exe = imageio_ffmpeg.get_ffmpeg_exe()
            if ff_exe and Path(ff_exe).is_file():
                return ff_exe
        except Exception:
            pass

    if required:
        if platform.system() == "Darwin":
            hint = f"brew install {name}"
        elif platform.system().lower() == "windows":
            hint = f"winget install Gyan.FFmpeg" if name in ("ffmpeg", "ffprobe") else f"pip install {name}"
        else:
            hint = f"sudo apt install {name}"
        raise FileNotFoundError(f"找不到 `{name}`，請先安裝（建議指令：`{hint}`）。")
    return None


def extract_youtube_id(url_or_id: str) -> str:
    s = (url_or_id or "").strip()
    if not s:
        return ""
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s
    for pat in (
        r"(?:v=|/v/|/embed/|/shorts/|/live/|youtu\.be/)([A-Za-z0-9_-]{11})",
        r"youtube\.com/watch\?.*?v=([A-Za-z0-9_-]{11})",
    ):
        m = re.search(pat, s)
        if m:
            return m.group(1)
    return ""


def sanitize_stem(name: str) -> str:
    """Sanitize filename stem safely for both macOS and Windows."""
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        return "轉錄結果"
    if cleaned.upper() in _WIN_RESERVED_NAMES:
        cleaned = f"{cleaned}_transcript"
    return cleaned[:120].rstrip(" .") or "轉錄結果"


def download_youtube_audio(url: str, work_dir: Path) -> tuple[Path, str, str]:
    """Download best audio from YouTube using yt-dlp (CLI or python -m yt_dlp)."""
    ensure_media_bins_on_path()
    yt_dlp_bin = find_bin("yt-dlp", required=False)
    yt_cmd = [yt_dlp_bin] if yt_dlp_bin else [sys.executable, "-m", "yt_dlp"]
    ffmpeg_bin = find_bin("ffmpeg", required=False)

    yt_id = extract_youtube_id(url)
    work_dir.mkdir(parents=True, exist_ok=True)

    title_proc = subprocess.run(
        [*yt_cmd, "--no-playlist", "--get-title", url],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    raw_title = (title_proc.stdout or "").strip().splitlines()[0] if title_proc.stdout else ""
    stem = sanitize_stem(raw_title or (f"YouTube_{yt_id}" if yt_id else "YouTube_轉錄"))

    out_tmpl = str(work_dir / f"{stem}.%(ext)s")
    print(f"📥 正在下載 YouTube 音軌：{stem}...", flush=True)
    dl_cmd = [
        *yt_cmd,
        "--no-playlist",
        "-f",
        "bestaudio/best",
        "-x",
        "--audio-format",
        "m4a",
        "--audio-quality",
        "0",
        "-o",
        out_tmpl,
    ]
    if ffmpeg_bin:
        dl_cmd.extend(["--ffmpeg-location", str(Path(ffmpeg_bin).resolve().parent)])
    dl_cmd.append(url)
    subprocess.run(dl_cmd, check=True)

    downloaded = sorted(work_dir.glob(f"{stem}.*"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not downloaded:
        raise RuntimeError("yt-dlp 下載完成但找不到音訊檔案。")
    return downloaded[0], stem, yt_id


def probe_duration_seconds(media_path: Path) -> float:
    """Probe media duration via ffprobe; returns 0.0 on failure."""
    try:
        ffprobe = find_bin("ffprobe", required=False)
        if not ffprobe:
            return 0.0
        res = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(media_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        return max(1.0, float((res.stdout or "0").strip()))
    except Exception:
        return 0.0


def resolve_asr_engine(preferred: str = "auto") -> str:
    """Resolve available ASR engine: 'mlx_whisper' or 'faster_whisper'."""
    pref = (preferred or "auto").strip().lower()
    if pref in ("mlx", "mlx-whisper", "mlx_whisper"):
        return "mlx_whisper"
    if pref in ("faster", "faster-whisper", "faster_whisper"):
        return "faster_whisper"

    if is_apple_silicon():
        try:
            import mlx_whisper  # noqa: F401
            return "mlx_whisper"
        except ImportError:
            pass
    try:
        import faster_whisper  # noqa: F401
        return "faster_whisper"
    except ImportError:
        pass
    try:
        import mlx_whisper  # noqa: F401
        return "mlx_whisper"
    except ImportError:
        pass
    raise RuntimeError(
        "找不到可用的語音辨識引擎（mlx-whisper 或 faster-whisper）。"
        "請先執行 `python scripts/setup.py` 安裝環境。"
    )


def _detect_faster_whisper_device() -> tuple[str, str]:
    """Return (device, compute_type) for faster-whisper."""
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
    except Exception:
        pass
    return "cpu", "int8"


def _resolve_model_size(model_size: str, engine: str, device: str = "cpu") -> str:
    val = (model_size or "auto").strip()
    if val and val.lower() != "auto":
        return val
    if engine == "mlx_whisper":
        return "large-v3"
    if device == "cuda":
        return "large-v3"
    return "medium"


def _transcribe_mlx(media_path: Path, model_size: str, language: str, initial_prompt: str) -> tuple[list[dict], str, float]:
    import mlx_whisper

    repo = MLX_MODEL_MAP.get(model_size, model_size)
    print(f"🎙️ 正在使用 MLX-Whisper（{repo}）進行 Apple Silicon GPU 加速轉錄（首次使用將自動下載模型）...", flush=True)
    result = mlx_whisper.transcribe(
        str(media_path),
        path_or_hf_repo=repo,
        language=language,
        word_timestamps=True,
        initial_prompt=initial_prompt,
        condition_on_previous_text=False,
        verbose=False,
    )
    raw_segments = result.get("segments") or []
    duration = probe_duration_seconds(media_path)
    if duration <= 0.0 and raw_segments:
        duration = max(1.0, float(raw_segments[-1].get("end", 1.0)))
    return raw_segments, repo, max(1.0, duration)


def _transcribe_faster(media_path: Path, model_size: str, language: str, initial_prompt: str) -> tuple[list[dict], str, float]:
    from faster_whisper import WhisperModel

    device, compute_type = _detect_faster_whisper_device()
    resolved_size = _resolve_model_size(model_size, "faster_whisper", device=device)
    model_id = FASTER_MODEL_MAP.get(resolved_size, resolved_size)
    print(
        f"🎙️ 正在使用 Faster-Whisper（{model_id} | device={device}, compute={compute_type}）進行本機轉錄（首次使用將自動下載模型）...",
        flush=True,
    )
    model = WhisperModel(model_id, device=device, compute_type=compute_type)
    segments_iter, info = model.transcribe(
        str(media_path),
        language=language,
        word_timestamps=True,
        initial_prompt=initial_prompt,
        condition_on_previous_text=False,
        vad_filter=True,
    )

    raw_segments: list[dict] = []
    for seg in segments_iter:
        words = []
        for w in seg.words or []:
            words.append({"start": float(w.start), "end": float(w.end), "word": str(w.word or "")})
        raw_segments.append(
            {
                "start": float(seg.start),
                "end": float(seg.end),
                "avg_logprob": getattr(seg, "avg_logprob", None),
                "no_speech_prob": getattr(seg, "no_speech_prob", None),
                "text": str(seg.text or ""),
                "words": words,
            }
        )

    duration = float(getattr(info, "duration", 0.0) or 0.0)
    if duration <= 0.0:
        duration = probe_duration_seconds(media_path)
    if duration <= 0.0 and raw_segments:
        duration = max(1.0, float(raw_segments[-1].get("end", 1.0)))
    return raw_segments, f"{model_id} ({device}/{compute_type})", max(1.0, duration)


def transcribe_media(
    media_path: Path,
    engine: str = "auto",
    model_size: str = "auto",
    language: str = "zh",
    positive_terms: list[str] | None = None,
    replace_rules: list[dict] | None = None,
    max_chars: int = 22,
    max_seconds: float = 6.0,
    auto_split: bool = True,
    auto_punctuation: bool = False,
    intro_music_seconds: float = 0.0,
    subtitle_watermark: str = "",
) -> dict:
    """Unified cross-platform transcription returning normalized cues & segments."""
    ensure_media_bins_on_path()
    resolved_engine = resolve_asr_engine(engine)

    pos_list = positive_terms or []
    terms_hint = ("專有名詞參考：" + "、".join(pos_list[:25]) + "。") if pos_list else ""
    initial_prompt = "以下是臺灣繁體中文內容，請使用繁體中文輸出，包含常見標點符號。" + terms_hint

    if resolved_engine == "mlx_whisper":
        eff_model = _resolve_model_size(model_size, "mlx_whisper")
        raw_segments, model_id, duration = _transcribe_mlx(media_path, eff_model, language, initial_prompt)
    else:
        raw_segments, model_id, duration = _transcribe_faster(media_path, model_size, language, initial_prompt)

    rows = []
    for seg in raw_segments:
        start = max(0.0, float(seg.get("start", 0.0)))
        end = min(duration, max(start, float(seg.get("end", start))))
        text = (seg.get("text") or "").strip()
        if start >= end or not text:
            continue
        words = []
        for w in seg.get("words") or []:
            w_s = max(start, min(end, float(w.get("start", start))))
            w_e = max(start, min(end, float(w.get("end", end))))
            w_txt = str(w.get("word", ""))
            if w_s < w_e and w_txt:
                words.append({"start": w_s, "end": w_e, "word": w_txt})
        rows.append(
            {
                "start": start,
                "end": end,
                "avg_logprob": seg.get("avg_logprob"),
                "no_speech_prob": seg.get("no_speech_prob"),
                "text": text,
                "words": words,
            }
        )

    if not rows:
        raise RuntimeError("未辨識出任何語音內容，請確認影音檔案是否包含語音。")

    converted, outputs, timing_methods, cues, rule_hits = friendly_exports(
        rows,
        duration,
        split=auto_split,
        punctuation=auto_punctuation,
        max_chars=max_chars,
        max_seconds=max_seconds,
        intro_music_seconds=intro_music_seconds,
        replace_rules=replace_rules or [],
        subtitle_watermark=subtitle_watermark,
    )
    print(
        f"✅ {resolved_engine} 轉錄與字幕清洗完成：由 {len(rows)} 段原始語音切分為 {len(cues)} 句標準字幕，套用替換規則 {rule_hits} 處。",
        flush=True,
    )
    return {
        "asr_engine": resolved_engine,
        "model_id": model_id,
        "duration": duration,
        "segments": converted,
        "outputs": outputs,
        "timing_methods": timing_methods,
        "cues": [{"start_ms": s, "end_ms": e, "text": t} for s, e, t in cues],
        "rule_hits": rule_hits,
    }
