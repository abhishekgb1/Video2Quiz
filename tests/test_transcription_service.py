from types import SimpleNamespace

from backend.services import transcription_service


def test_transcribe_audio_uses_low_memory_whisper_and_preserves_timestamps(tmp_path, monkeypatch):
    audio_path = tmp_path / "audio.wav"
    audio_path.write_bytes(b"test")
    calls = {}

    class FakeModel:
        def transcribe(self, path, **options):
            calls["path"] = path
            calls["options"] = options
            return iter([
                SimpleNamespace(start=0.25, end=1.5, text=" First sentence. "),
                SimpleNamespace(start=1.5, end=3.0, text="Second sentence."),
            ]), SimpleNamespace(language="en")

    monkeypatch.setattr(transcription_service, "_load_whisper_model", lambda _name: FakeModel())
    monkeypatch.setattr(transcription_service, "TRANSCRIPT_DIR", tmp_path)

    result = transcription_service.transcribe_audio(audio_path, 17)

    assert calls["options"] == {"beam_size": 1, "condition_on_previous_text": False}
    assert result["language"] == "en"
    assert result["text"] == "First sentence. Second sentence."
    assert result["segments"][0] == {"start": 0.25, "end": 1.5, "text": "First sentence."}
    assert (tmp_path / "video_17.json").exists()
