"""A lecture recording → transcript → teaching feedback (FR-7.8, D-28)."""
import os
import tempfile
from pathlib import Path

from .ai_tools import parse_transcript, teaching_feedback
from .llm import LLMClient, LLMError, OfflineClient

MAX_RECORDING_MB = 200
MEDIA_TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".ogg": "audio/ogg",
               ".flac": "audio/flac", ".webm": "video/webm", ".mp4": "video/mp4", ".mov": "video/quicktime"}


def media_type(filename: str) -> str:
    kind = MEDIA_TYPES.get(Path(filename or "").suffix.lower())
    if kind is None:
        raise ValueError(f"Choose an audio or video file ({', '.join(MEDIA_TYPES)})")
    return kind


def check_can_transcribe(llm: LLMClient) -> None:
    """Say it before a long upload is processed, not after."""
    if isinstance(llm, OfflineClient):
        raise ValueError("Transcribing needs an AI provider: add a Gemini or OpenAI key in Settings")
    if not llm.can_transcribe:
        raise ValueError("This provider can't transcribe recordings. Choose Gemini or OpenAI in Settings, "
                         "or upload a transcript")


def save_temporarily(upload) -> str:
    """The recording is kept only while it is being transcribed."""
    fd, path = tempfile.mkstemp(suffix=Path(upload.filename).suffix.lower(), prefix="recording-")
    os.close(fd)
    upload.save(path)
    return path


def transcribe_and_review(path: str, kind: str, llm: LLMClient, progress) -> dict:
    """Returns {"transcript", "engine", "report", "stats", "note"}. The recording is always deleted."""
    try:
        progress("Transcribing the recording… this can take a few minutes")
        transcript = llm.transcribe(path, kind)
    finally:
        os.unlink(path)
    if not parse_transcript(transcript)[0].strip():
        raise LLMError("No speech was found in the recording")
    progress("Writing the feedback…")
    return {"transcript": transcript, **teaching_feedback(transcript, llm)}
