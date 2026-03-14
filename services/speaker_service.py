"""Speaker identification via SpeechBrain ECAPA-TDNN embeddings."""
import io
import asyncio
import logging
import numpy as np
import torch
import torchaudio
from scipy.spatial.distance import cosine

logger = logging.getLogger(__name__)
from pydub import AudioSegment
from speechbrain.inference.speaker import EncoderClassifier
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from models import Speaker, SpeakerEmbedding
from config import SPEAKER_MATCH_THRESHOLD

_encoder: EncoderClassifier | None = None
_lock = asyncio.Lock()


def get_encoder() -> EncoderClassifier:
    """Lazy-load the SpeechBrain encoder (heavy, ~200MB)."""
    global _encoder
    if _encoder is None:
        _encoder = EncoderClassifier.from_hparams(
            source="speechbrain/spkrec-ecapa-voxceleb",
            savedir="pretrained_models/spkrec-ecapa-voxceleb",
        )
    return _encoder


def pydub_to_tensor(audio: AudioSegment) -> torch.Tensor:
    """Convert pydub AudioSegment to torch tensor for SpeechBrain."""
    # Ensure 16kHz mono 16-bit
    audio = audio.set_frame_rate(16000).set_channels(1).set_sample_width(2)
    # Convert raw samples directly to tensor (avoids torchaudio backend issues)
    samples = np.array(audio.get_array_of_samples(), dtype=np.float32)
    samples = samples / 32768.0  # normalize int16 to [-1, 1]
    waveform = torch.from_numpy(samples).unsqueeze(0)  # [1, num_samples]
    return waveform


def extract_embedding(audio: AudioSegment) -> np.ndarray | None:
    """Extract a 192-dim embedding from audio segment.
    Returns None if audio is too short.
    """
    if len(audio) < 1000:  # less than 1 second
        return None
    encoder = get_encoder()
    waveform = pydub_to_tensor(audio)
    with torch.no_grad():
        emb = encoder.encode_batch(waveform)  # [1, 1, 192]
    return emb.squeeze().cpu().numpy()  # [192]


def embedding_to_bytes(emb: np.ndarray) -> bytes:
    return emb.astype(np.float32).tobytes()


def bytes_to_embedding(data: bytes) -> np.ndarray:
    return np.frombuffer(data, dtype=np.float32)


def compare_embeddings(emb1: np.ndarray, emb2: np.ndarray) -> float:
    """Return cosine distance (0 = identical, 1 = opposite)."""
    return float(cosine(emb1, emb2))


async def identify_speaker(session: AsyncSession, embedding: np.ndarray,
                           threshold: float | None = None) -> tuple[Speaker | None, float]:
    """Find the best matching speaker in the database.

    Returns (speaker, confidence) where confidence = 1 - cosine_distance.
    Returns (None, 0) if no match found above threshold.
    """
    if threshold is None:
        threshold = SPEAKER_MATCH_THRESHOLD

    stmt = select(Speaker).options(selectinload(Speaker.embeddings))
    result = await session.execute(stmt)
    speakers = result.scalars().all()

    logger.info(f"Identifying speaker against {len(speakers)} known speakers (threshold={threshold})")

    best_speaker = None
    best_distance = float("inf")

    for speaker in speakers:
        for se in speaker.embeddings:
            stored_emb = bytes_to_embedding(se.embedding)
            dist = compare_embeddings(embedding, stored_emb)
            logger.info(f"  vs '{speaker.name}' (emb #{se.id}): cosine_dist={dist:.4f}")
            if dist < best_distance:
                best_distance = dist
                best_speaker = speaker

    if best_speaker and best_distance < threshold:
        confidence = round(1 - best_distance, 3)
        logger.info(f"  MATCH: '{best_speaker.name}' dist={best_distance:.4f} conf={confidence}")
        return best_speaker, confidence

    logger.info(f"  NO MATCH: best was '{best_speaker.name if best_speaker else 'none'}' dist={best_distance:.4f} > threshold {threshold}")
    return None, 0.0


async def enroll_speaker(session: AsyncSession, name: str, embedding: np.ndarray,
                         audio_sample_path: str | None = None,
                         source_transcript_id: int | None = None) -> Speaker:
    """Create a new speaker and save their embedding."""
    speaker = Speaker(name=name)
    session.add(speaker)
    await session.flush()

    se = SpeakerEmbedding(
        speaker_id=speaker.id,
        embedding=embedding_to_bytes(embedding),
        audio_sample_path=audio_sample_path,
        source_transcript_id=source_transcript_id,
    )
    session.add(se)
    await session.commit()
    await session.refresh(speaker)
    return speaker


async def add_embedding_to_speaker(session: AsyncSession, speaker_id: int,
                                   embedding: np.ndarray,
                                   audio_sample_path: str | None = None,
                                   source_transcript_id: int | None = None):
    """Add an additional embedding to an existing speaker (improves accuracy).
    Skips if an embedding from this transcript already exists for this speaker.
    """
    if source_transcript_id is not None:
        existing = await session.execute(
            select(SpeakerEmbedding).where(
                SpeakerEmbedding.speaker_id == speaker_id,
                SpeakerEmbedding.source_transcript_id == source_transcript_id,
            )
        )
        if existing.scalar_one_or_none():
            return  # already have embedding from this transcript

    se = SpeakerEmbedding(
        speaker_id=speaker_id,
        embedding=embedding_to_bytes(embedding),
        audio_sample_path=audio_sample_path,
        source_transcript_id=source_transcript_id,
    )
    session.add(se)
    await session.commit()
