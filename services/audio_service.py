"""Audio processing: segment extraction, format conversion."""
import os
import uuid
from pydub import AudioSegment
from config import SPEAKER_SAMPLES_DIR


def load_audio(file_path: str) -> AudioSegment:
    """Load audio file in any supported format."""
    ext = os.path.splitext(file_path)[1].lower().lstrip(".")
    if ext == "m4a":
        ext = "mp4"
    return AudioSegment.from_file(file_path, format=ext if ext else None)


def extract_speaker_audio(audio: AudioSegment, segments: list[dict], speaker: int,
                          max_duration_ms: int = 30000) -> AudioSegment | None:
    """Extract and concatenate all segments for a given speaker.
    Returns up to max_duration_ms of audio, or None if too short.
    """
    speaker_segments = [s for s in segments if s["speaker"] == speaker]
    if not speaker_segments:
        return None

    combined = AudioSegment.empty()
    for seg in speaker_segments:
        start_ms = int(seg["start"] * 1000)
        end_ms = int(seg["end"] * 1000)
        chunk = audio[start_ms:end_ms]
        combined += chunk
        if len(combined) >= max_duration_ms:
            combined = combined[:max_duration_ms]
            break

    if len(combined) < 1000:  # less than 1 second
        return None

    return combined


def save_speaker_sample(audio: AudioSegment, transcript_id: int, dg_speaker: int) -> str:
    """Save a short audio sample for a speaker. Returns the file path."""
    os.makedirs(SPEAKER_SAMPLES_DIR, exist_ok=True)
    sample = audio[:min(len(audio), 10000)]  # max 10 seconds
    # Convert to 16kHz mono WAV for consistency
    sample = sample.set_frame_rate(16000).set_channels(1)
    filename = f"t{transcript_id}_s{dg_speaker}_{uuid.uuid4().hex[:8]}.wav"
    filepath = os.path.join(SPEAKER_SAMPLES_DIR, filename)
    sample.export(filepath, format="wav")
    return filepath


def audio_to_16k_mono(audio: AudioSegment) -> AudioSegment:
    """Convert audio to 16kHz mono (required for SpeechBrain)."""
    return audio.set_frame_rate(16000).set_channels(1).set_sample_width(2)
