import json, logging
from pathlib import Path
from sqlalchemy.orm import Session
from backend.database.database import SessionLocal
from backend.models.video import Transcript, Video
from backend.services.quiz_service import persist_questions
from backend.services.transcription_service import extract_audio, extract_visual_text, transcribe_audio
logger = logging.getLogger(__name__)


def recover_interrupted_jobs() -> int:
    """Mark jobs interrupted by a host restart instead of leaving them stuck."""
    db: Session = SessionLocal()
    try:
        count = db.query(Video).filter(Video.status.in_({
            "extracting_audio", "transcribing", "extracting_visual_text", "generating_quiz"
        })).update({
            Video.status: "failed",
            Video.progress_message: "Processing was interrupted by a server restart. Delete this item and upload it again.",
            Video.error_message: "The processing server restarted before this job completed. Please upload the video again.",
        }, synchronize_session=False)
        db.commit()
        return count
    except Exception:
        db.rollback()
        logger.exception("Could not recover interrupted video jobs")
        return 0
    finally:
        db.close()

def process_video(video_id: int):
    db: Session = SessionLocal()
    try:
        video = db.query(Video).filter(Video.id == video_id).first()
        if not video:
            return
        video.status, video.error_message = "extracting_audio", None
        video.progress_message = "Preparing audio for transcription with FFmpeg."
        db.commit()
        audio_path = extract_audio(Path(video.file_path), video_id)
        video.status = "transcribing"
        video.progress_message = "Memory-efficient Whisper is transcribing speech and creating timestamps."
        db.commit()
        data = transcribe_audio(audio_path, video_id)
        video.status = "extracting_visual_text"
        video.progress_message = "Sampling video frames and reading slide text."
        db.commit()
        visual_text = extract_visual_text(Path(video.file_path), video_id, video.duration_seconds)
        transcript = db.query(Transcript).filter(Transcript.video_id == video_id).first()
        if transcript is None:
            transcript = Transcript(video_id=video_id, text=data["text"])
            db.add(transcript)
        transcript.text = data["text"]
        transcript.language = data.get("language")
        transcript.segments_json = json.dumps(data.get("segments", []), ensure_ascii=False)
        transcript.visual_text_json = json.dumps(visual_text, ensure_ascii=False)
        db.commit()
        video.status = "generating_quiz"
        video.progress_message = "Building quiz questions from transcript and slide evidence."
        db.commit()
        data["visual_text"] = visual_text
        count = persist_questions(db, video_id, data, count=5)
        video.status = "completed" if data["text"] or count else "completed_no_speech"
        video.progress_message = "Processing complete." if count or not data["text"] else "Transcript saved; the source did not contain enough distinct terms for quiz questions."
        if not count and data["text"]:
            video.error_message = "Transcription completed, but baseline generator could not make questions."
        db.commit()
    except Exception as exc:
        logger.exception("Video processing failed for video_id=%s", video_id)
        db.rollback()
        video = db.query(Video).filter(Video.id == video_id).first()
        if video:
            video.status, video.error_message = "failed", str(exc)[:4000]
            video.progress_message = "Processing stopped. Review the error details and retry."
            db.commit()
    finally:
        db.close()
