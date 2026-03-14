"""Speaker management endpoints."""
import os
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from database import get_db
from models import Speaker, SpeakerEmbedding, TranscriptSpeaker
from services import speaker_service, audio_service

router = APIRouter(prefix="/api/speakers", tags=["speakers"])


@router.get("")
async def list_speakers(db: AsyncSession = Depends(get_db)):
    """List all known speakers with embedding count."""
    stmt = select(Speaker).options(selectinload(Speaker.embeddings)).order_by(Speaker.name)
    result = await db.execute(stmt)
    speakers = result.scalars().all()

    # Count appearances in transcripts
    items = []
    for s in speakers:
        count_stmt = select(func.count(TranscriptSpeaker.id)).where(
            TranscriptSpeaker.speaker_id == s.id
        )
        count = (await db.execute(count_stmt)).scalar() or 0
        items.append({
            "id": s.id,
            "name": s.name,
            "embeddings_count": len(s.embeddings),
            "appearances": count,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        })

    return {"items": items}


@router.put("/{speaker_id}")
async def update_speaker(speaker_id: int, body: dict, db: AsyncSession = Depends(get_db)):
    """Rename a speaker."""
    stmt = select(Speaker).where(Speaker.id == speaker_id)
    speaker = (await db.execute(stmt)).scalar_one_or_none()
    if not speaker:
        raise HTTPException(404, "Speaker not found")

    if "name" in body:
        speaker.name = body["name"]

        # Update all transcript speaker labels
        ts_stmt = select(TranscriptSpeaker).where(TranscriptSpeaker.speaker_id == speaker_id)
        ts_result = await db.execute(ts_stmt)
        for ts in ts_result.scalars():
            ts.speaker_label = body["name"]

    await db.commit()
    return {"ok": True}


@router.delete("/{speaker_id}")
async def delete_speaker(speaker_id: int, db: AsyncSession = Depends(get_db)):
    """Delete a speaker and their embeddings."""
    stmt = select(Speaker).options(selectinload(Speaker.embeddings)).where(Speaker.id == speaker_id)
    speaker = (await db.execute(stmt)).scalar_one_or_none()
    if not speaker:
        raise HTTPException(404, "Speaker not found")

    # Clear references in transcript_speakers
    ts_stmt = select(TranscriptSpeaker).where(TranscriptSpeaker.speaker_id == speaker_id)
    ts_result = await db.execute(ts_stmt)
    for ts in ts_result.scalars():
        ts.speaker_id = None
        ts.speaker_label = ""
        ts.confidence = 0.0

    # Delete audio samples from embeddings
    for emb in speaker.embeddings:
        if emb.audio_sample_path and os.path.exists(emb.audio_sample_path):
            try:
                os.remove(emb.audio_sample_path)
            except OSError:
                pass

    await db.delete(speaker)
    await db.commit()
    return {"ok": True}


@router.post("/enroll")
async def enroll_speaker_from_audio(
    file: UploadFile = File(...),
    name: str = Form(...),
    db: AsyncSession = Depends(get_db),
):
    """Enroll a new speaker from a clean audio sample."""
    import tempfile
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=os.path.splitext(file.filename or ".wav")[1])
    content = await file.read()
    tmp.write(content)
    tmp.close()

    try:
        audio = audio_service.load_audio(tmp.name)
        audio = audio_service.audio_to_16k_mono(audio)

        if len(audio) < 3000:
            raise HTTPException(400, "Audio sample too short. Need at least 3 seconds.")

        embedding = speaker_service.extract_embedding(audio)
        if embedding is None:
            raise HTTPException(400, "Could not extract voice embedding from audio.")

        # Save sample
        os.makedirs("speaker_samples", exist_ok=True)
        import uuid
        sample_path = f"speaker_samples/enroll_{uuid.uuid4().hex[:8]}.wav"
        audio[:10000].export(sample_path, format="wav")

        speaker = await speaker_service.enroll_speaker(
            db, name, embedding, audio_sample_path=sample_path
        )

        return {"id": speaker.id, "name": speaker.name}
    finally:
        os.unlink(tmp.name)


@router.get("/sample/{filename}")
async def get_speaker_sample(filename: str):
    """Serve an audio sample file."""
    filepath = os.path.join("speaker_samples", filename)
    if not os.path.exists(filepath):
        raise HTTPException(404, "Sample not found")
    return FileResponse(filepath, media_type="audio/wav")
