"""DeepGram Nova-3 transcription + diarization service."""
import httpx
from pathlib import Path
from config import DEEPGRAM_API_KEY

MIME_MAP = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
    ".webm": "audio/webm",
    ".mp4": "audio/mp4",
    ".aac": "audio/aac",
}


async def transcribe(file_path: str, language: str = "ru", keywords: list[str] | None = None) -> dict:
    """Send audio to DeepGram and return parsed segments.

    Returns:
        {
            "segments": [{"speaker": int, "start": float, "end": float, "text": str}, ...],
            "duration": float,
            "speakers_count": int,
            "confidence": float,
            "full_transcript": str,
        }
    """
    ext = Path(file_path).suffix.lower()
    content_type = MIME_MAP.get(ext, "audio/mpeg")

    params = {
        "model": "nova-3",
        "language": language if language != "multi" else None,
        "detect_language": "true" if language == "multi" else "false",
        "diarize": "true",
        "smart_format": "true",
        "punctuate": "true",
        "utterances": "false",
    }
    # Remove None values
    params = {k: v for k, v in params.items() if v is not None}

    # Build query string manually to support repeated 'keywords' params
    query_parts = [f"{k}={v}" for k, v in params.items()]
    if keywords:
        for kw in keywords[:100]:  # DeepGram limit
            kw = kw.strip()
            if kw:
                query_parts.append(f"keywords={kw}")

    query_string = "&".join(query_parts)

    with open(file_path, "rb") as f:
        audio_data = f.read()

    async with httpx.AsyncClient(timeout=600.0) as client:
        resp = await client.post(
            f"https://api.deepgram.com/v1/listen?{query_string}",
            headers={
                "Authorization": f"Token {DEEPGRAM_API_KEY}",
                "Content-Type": content_type,
            },
            content=audio_data,
        )
        resp.raise_for_status()
        data = resp.json()

    result = data.get("results", {})
    channels = result.get("channels", [])
    if not channels:
        return {"segments": [], "duration": 0, "speakers_count": 0, "confidence": 0, "full_transcript": ""}

    alt = channels[0].get("alternatives", [{}])[0]
    words = alt.get("words", [])
    full_transcript = alt.get("transcript", "")
    avg_confidence = alt.get("confidence", 0)
    duration = result.get("duration", 0) or data.get("metadata", {}).get("duration", 0)

    # Group consecutive words by speaker into segments
    segments = []
    current_speaker = None
    current_words = []
    current_start = 0
    current_end = 0
    speakers_set = set()

    for w in words:
        speaker = w.get("speaker", 0)
        speakers_set.add(speaker)
        word_text = w.get("punctuated_word", w.get("word", ""))

        if speaker != current_speaker and current_words:
            segments.append({
                "speaker": current_speaker,
                "start": current_start,
                "end": current_end,
                "text": " ".join(current_words),
            })
            current_words = []

        if not current_words:
            current_start = w.get("start", 0)
            current_speaker = speaker

        current_words.append(word_text)
        current_end = w.get("end", 0)

    if current_words:
        segments.append({
            "speaker": current_speaker,
            "start": current_start,
            "end": current_end,
            "text": " ".join(current_words),
        })

    return {
        "segments": segments,
        "duration": duration,
        "speakers_count": len(speakers_set),
        "confidence": avg_confidence,
        "full_transcript": full_transcript,
    }
