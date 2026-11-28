import json, os, subprocess
from pathlib import Path
from dotenv import load_dotenv
from backend.utils.storage import AUDIO_DIR, TRANSCRIPT_DIR
load_dotenv()


def _load_whisper_model(model_name: str):
    from faster_whisper import WhisperModel
    # CTranslate2's int8 CPU path uses substantially less memory than the
    # PyTorch implementation and fits on Render's 512 MiB free instances.
    return WhisperModel(
        model_name,
        device="cpu",
        compute_type="int8",
        cpu_threads=max(1, int(os.getenv("WHISPER_CPU_THREADS", "1"))),
        num_workers=1,
    )

def extract_audio(video_path: Path, video_id: int) -> Path:
    output_path = AUDIO_DIR / f"video_{video_id}.wav"
    command = ["ffmpeg", "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000",
               "-acodec", "pcm_s16le", str(output_path)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=3600)
    except FileNotFoundError as exc:
        raise RuntimeError("FFmpeg not found. Install it and ensure ffmpeg.exe is on PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Audio extraction timed out.") from exc
    if result.returncode != 0 or not output_path.exists():
        raise RuntimeError(f"FFmpeg audio extraction failed: {(result.stderr or 'Unknown error')[-1200:]}")
    return output_path

def transcribe_audio(audio_path: Path, video_id: int) -> dict:
    try:
        model = _load_whisper_model(os.getenv("WHISPER_MODEL", "tiny"))
    except ImportError as exc:
        raise RuntimeError("Whisper is not installed. Run pip install -r requirements.txt.") from exc
    segments, info = model.transcribe(
        str(audio_path),
        beam_size=1,
        condition_on_previous_text=False,
    )
    rows = [{"start": round(float(segment.start), 2),
             "end": round(float(segment.end), 2),
             "text": str(segment.text).strip()} for segment in segments]
    payload = {"video_id": video_id, "language": getattr(info, "language", None),
               "text": " ".join(row["text"] for row in rows).strip(),
               "segments": rows}
    (TRANSCRIPT_DIR / f"video_{video_id}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def extract_visual_text(video_path: Path, video_id: int, duration_seconds: int | None = None) -> list[dict]:
    """Sample a bounded set of frames and OCR readable slide text when available."""
    if os.getenv("ENABLE_VISUAL_OCR", "true").strip().lower() not in {"1", "true", "yes", "on"}:
        return []
    try:
        import cv2
        import pytesseract
    except ImportError:
        return []
    executable = os.getenv("TESSERACT_CMD")
    if executable:
        pytesseract.pytesseract.tesseract_cmd = executable
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        return []
    try:
        fps = capture.get(cv2.CAP_PROP_FPS) or 0
        frame_count = capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        duration = duration_seconds or (frame_count / fps if fps > 0 else 0)
        if duration <= 0:
            return []
        interval = max(5, int(os.getenv("OCR_SAMPLE_INTERVAL_SECONDS", "30")))
        max_frames = max(1, min(120, int(os.getenv("OCR_MAX_FRAMES", "120"))))
        sample_times = list(range(0, int(duration), interval))[:max_frames]
        results, seen = [], set()
        for timestamp in sample_times:
            capture.set(cv2.CAP_PROP_POS_MSEC, timestamp * 1000)
            ok, frame = capture.read()
            if not ok or frame is None:
                continue
            height, width = frame.shape[:2]
            scale = min(1.0, 1280 / max(width, height))
            if scale < 1:
                frame = cv2.resize(frame, (int(width * scale), int(height * scale)))
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
            text = " ".join(pytesseract.image_to_string(gray, config="--psm 6").split())
            normalized = " ".join(text.casefold().split())
            if len(text) < 8 or normalized in seen:
                continue
            seen.add(normalized)
            results.append({"timestamp_seconds": timestamp, "text": text[:2000]})
        return results
    finally:
        capture.release()
