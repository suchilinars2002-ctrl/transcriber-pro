"""Transcript endpoints: upload, list, detail, update, delete, export."""
import os
import asyncio
import uuid
import logging
from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException, BackgroundTasks
from fastapi.responses import Response
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from database import get_db, async_session
from models import Transcript, Segment, TranscriptSpeaker
from services import deepgram_service, audio_service, speaker_service, export_service
from config import UPLOAD_DIR

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/transcripts", tags=["transcripts"])


async def _process_transcript(transcript_id: int, file_path: str, language: str,
                              keywords: list[str] | None = None):
    """Background task: transcribe, diarize, identify speakers."""
    async with async_session() as session:
        try:
            # 1. DeepGram transcription
            dg_result = await deepgram_service.transcribe(file_path, language, keywords=keywords)

            # 2. Load audio for speaker embedding extraction
            audio = await asyncio.to_thread(audio_service.load_audio, file_path)
            dg_segments = dg_result["segments"]
            speakers_in_audio = set(s["speaker"] for s in dg_segments)

            # 3. For each speaker, extract embedding and try to identify
            ts_records = []
            for dg_spk in sorted(speakers_in_audio):
                spk_audio = await asyncio.to_thread(
                    audio_service.extract_speaker_audio, audio, dg_segments, dg_spk
                )

                embedding = None
                matched_speaker = None
                confidence = 0.0
                sample_path = None

                if spk_audio and len(spk_audio) >= 1000:
                    # Save audio sample
                    sample_path = await asyncio.to_thread(
                        audio_service.save_speaker_sample, spk_audio, transcript_id, dg_spk
                    )
                    # Extract embedding
                    embedding = await asyncio.to_thread(speaker_service.extract_embedding, spk_audio)

                    if embedding is not None:
                        # Try to identify
                        matched_speaker, confidence = await speaker_service.identify_speaker(
                            session, embedding
                        )

                label = ""
                speaker_id = None
                if matched_speaker:
                    label = matched_speaker.name
                    speaker_id = matched_speaker.id

                ts = TranscriptSpeaker(
                    transcript_id=transcript_id,
                    dg_speaker=dg_spk,
                    speaker_id=speaker_id,
                    speaker_label=label,
                    embedding=speaker_service.embedding_to_bytes(embedding) if embedding is not None else None,
                    confidence=confidence,
                    audio_sample_path=sample_path,
                )
                ts_records.append(ts)
                session.add(ts)

            # 4. Build speaker_id lookup for segments
            speaker_lookup = {ts.dg_speaker: ts.speaker_id for ts in ts_records}

            # 5. Save segments
            for seg_data in dg_segments:
                seg = Segment(
                    transcript_id=transcript_id,
                    dg_speaker=seg_data["speaker"],
                    speaker_id=speaker_lookup.get(seg_data["speaker"]),
                    text=seg_data["text"],
                    start_time=seg_data["start"],
                    end_time=seg_data["end"],
                )
                session.add(seg)

            # 6. Update transcript record
            stmt = select(Transcript).where(Transcript.id == transcript_id)
            result = await session.execute(stmt)
            transcript = result.scalar_one()
            transcript.status = "completed"
            transcript.duration = dg_result["duration"]
            transcript.speakers_count = dg_result["speakers_count"]
            transcript.confidence = dg_result["confidence"]
            if not transcript.title:
                transcript.title = transcript.original_filename

            await session.commit()

        except Exception as e:
            logger.exception(f"Error processing transcript {transcript_id}")
            try:
                stmt = select(Transcript).where(Transcript.id == transcript_id)
                result = await session.execute(stmt)
                transcript = result.scalar_one_or_none()
                if transcript:
                    transcript.status = "error"
                    transcript.error_message = str(e)[:1000]
                    await session.commit()
            except Exception:
                pass
        finally:
            pass  # keep uploaded file for clip playback


@router.post("")
async def upload_transcript(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    language: str = Form("ru"),
    keywords: str = Form(""),
    folder_id: int | None = Form(None),
    db: AsyncSession = Depends(get_db),
):
    """Upload audio file for transcription."""
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    ext = os.path.splitext(file.filename or "audio.mp3")[1]
    safe_name = f"{uuid.uuid4().hex}{ext}"
    file_path = os.path.join(UPLOAD_DIR, safe_name)

    content = await file.read()
    with open(file_path, "wb") as f:
        f.write(content)

    kw_list = [k.strip() for k in keywords.split(",") if k.strip()] if keywords else None

    transcript = Transcript(
        original_filename=file.filename or "audio",
        file_path=file_path,
        language=language,
        status="processing",
        folder_id=folder_id,
    )
    db.add(transcript)
    await db.commit()
    await db.refresh(transcript)

    background_tasks.add_task(_process_transcript, transcript.id, file_path, language, kw_list)

    return {"id": transcript.id, "status": "processing"}


@router.get("")
async def list_transcripts(
    page: int = 1,
    limit: int = 20,
    folder_id: int | None = None,
    search: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """List transcripts, newest first. Optional folder and search filters."""
    offset = (page - 1) * limit
    count_stmt = select(func.count(Transcript.id))
    base_stmt = select(Transcript)

    if folder_id is not None:
        count_stmt = count_stmt.where(Transcript.folder_id == folder_id)
        base_stmt = base_stmt.where(Transcript.folder_id == folder_id)
    if search:
        like = f"%{search}%"
        count_stmt = count_stmt.where(
            Transcript.title.ilike(like) | Transcript.original_filename.ilike(like)
        )
        base_stmt = base_stmt.where(
            Transcript.title.ilike(like) | Transcript.original_filename.ilike(like)
        )

    total = (await db.execute(count_stmt)).scalar() or 0

    stmt = base_stmt.order_by(Transcript.created_at.desc()).offset(offset).limit(limit)
    result = await db.execute(stmt)
    transcripts = result.scalars().all()

    # Stats for sidebar
    stats_total = (await db.execute(select(func.count(Transcript.id)))).scalar() or 0
    stats_dur = (await db.execute(select(func.coalesce(func.sum(Transcript.duration), 0)))).scalar() or 0

    return {
        "items": [_serialize_transcript(t) for t in transcripts],
        "total": total,
        "page": page,
        "pages": (total + limit - 1) // limit,
        "stats": {"total_transcripts": stats_total, "total_duration": stats_dur},
    }


@router.post("/{transcript_id}/move")
async def move_transcript(transcript_id: int, body: dict, db: AsyncSession = Depends(get_db)):
    """Move transcript to a folder (or null to unfiled)."""
    stmt = select(Transcript).where(Transcript.id == transcript_id)
    result = await db.execute(stmt)
    transcript = result.scalar_one_or_none()
    if not transcript:
        raise HTTPException(404, "Transcript not found")

    transcript.folder_id = body.get("folder_id")
    await db.commit()
    return {"ok": True}


@router.get("/{transcript_id}")
async def get_transcript(transcript_id: int, db: AsyncSession = Depends(get_db)):
    """Get full transcript with segments and speaker mappings."""
    stmt = (
        select(Transcript)
        .options(selectinload(Transcript.segments), selectinload(Transcript.transcript_speakers))
        .where(Transcript.id == transcript_id)
    )
    result = await db.execute(stmt)
    transcript = result.scalar_one_or_none()
    if not transcript:
        raise HTTPException(404, "Transcript not found")

    return _serialize_transcript_full(transcript)


@router.put("/{transcript_id}")
async def update_transcript(transcript_id: int, body: dict, db: AsyncSession = Depends(get_db)):
    """Update transcript title."""
    stmt = select(Transcript).where(Transcript.id == transcript_id)
    result = await db.execute(stmt)
    transcript = result.scalar_one_or_none()
    if not transcript:
        raise HTTPException(404, "Transcript not found")

    if "title" in body:
        transcript.title = body["title"]
    await db.commit()
    return {"ok": True}


@router.delete("/{transcript_id}")
async def delete_transcript(transcript_id: int, db: AsyncSession = Depends(get_db)):
    """Delete transcript and all related data."""
    stmt = (
        select(Transcript)
        .options(selectinload(Transcript.transcript_speakers))
        .where(Transcript.id == transcript_id)
    )
    result = await db.execute(stmt)
    transcript = result.scalar_one_or_none()
    if not transcript:
        raise HTTPException(404, "Transcript not found")

    # Delete audio samples
    for ts in transcript.transcript_speakers:
        if ts.audio_sample_path and os.path.exists(ts.audio_sample_path):
            try:
                os.remove(ts.audio_sample_path)
            except OSError:
                pass

    await db.delete(transcript)
    await db.commit()
    return {"ok": True}


@router.post("/{transcript_id}/assign-speaker")
async def assign_speaker(transcript_id: int, body: dict, db: AsyncSession = Depends(get_db)):
    """Assign a speaker to a DeepGram speaker slot.

    body: {
        "dg_speaker": int,
        "speaker_id": int | null (existing speaker),
        "new_speaker_name": str | null (create new speaker)
    }
    """
    dg_speaker = body.get("dg_speaker")
    speaker_id = body.get("speaker_id")
    new_name = body.get("new_speaker_name")

    # Find the TranscriptSpeaker record
    stmt = select(TranscriptSpeaker).where(
        TranscriptSpeaker.transcript_id == transcript_id,
        TranscriptSpeaker.dg_speaker == dg_speaker,
    )
    result = await db.execute(stmt)
    ts = result.scalar_one_or_none()
    if not ts:
        raise HTTPException(404, "Speaker mapping not found")

    emb_array = speaker_service.bytes_to_embedding(ts.embedding) if ts.embedding else None

    if new_name:
        # Create new speaker and enroll
        if emb_array is not None:
            speaker = await speaker_service.enroll_speaker(
                db, new_name, emb_array,
                audio_sample_path=ts.audio_sample_path,
                source_transcript_id=transcript_id,
            )
            ts.speaker_id = speaker.id
            ts.speaker_label = speaker.name
            ts.confidence = 1.0
        else:
            from models import Speaker
            speaker = Speaker(name=new_name)
            db.add(speaker)
            await db.flush()
            ts.speaker_id = speaker.id
            ts.speaker_label = new_name
    elif speaker_id:
        # Assign to existing speaker
        from models import Speaker
        stmt2 = select(Speaker).where(Speaker.id == speaker_id)
        speaker = (await db.execute(stmt2)).scalar_one_or_none()
        if not speaker:
            raise HTTPException(404, "Speaker not found")

        ts.speaker_id = speaker.id
        ts.speaker_label = speaker.name
        ts.confidence = 1.0

        # Add this embedding to the speaker's profile for better future matching
        if emb_array is not None:
            await speaker_service.add_embedding_to_speaker(
                db, speaker.id, emb_array,
                audio_sample_path=ts.audio_sample_path,
                source_transcript_id=transcript_id,
            )
    else:
        # Clear assignment
        ts.speaker_id = None
        ts.speaker_label = ""
        ts.confidence = 0.0

    # Update all segments with this dg_speaker in this transcript
    seg_stmt = select(Segment).where(
        Segment.transcript_id == transcript_id,
        Segment.dg_speaker == dg_speaker,
    )
    seg_result = await db.execute(seg_stmt)
    for seg in seg_result.scalars():
        seg.speaker_id = ts.speaker_id

    await db.commit()
    return {"ok": True, "speaker_id": ts.speaker_id, "speaker_label": ts.speaker_label}


@router.post("/{transcript_id}/reassign-segment")
async def reassign_segment(transcript_id: int, body: dict, db: AsyncSession = Depends(get_db)):
    """Reassign a segment to a different speaker.
    This fixes DeepGram diarization errors and corrects embeddings.

    body: {
        "segment_id": int,
        "target_dg_speaker": int  -- which speaker slot to move this segment to
    }
    """
    segment_id = body.get("segment_id")
    target_dg = body.get("target_dg_speaker")

    if segment_id is None or target_dg is None:
        raise HTTPException(400, "segment_id and target_dg_speaker required")

    # Get the segment
    seg_stmt = select(Segment).where(Segment.id == segment_id, Segment.transcript_id == transcript_id)
    seg = (await db.execute(seg_stmt)).scalar_one_or_none()
    if not seg:
        raise HTTPException(404, "Segment not found")

    old_dg = seg.dg_speaker

    # Get target TranscriptSpeaker mapping
    ts_stmt = select(TranscriptSpeaker).where(
        TranscriptSpeaker.transcript_id == transcript_id,
        TranscriptSpeaker.dg_speaker == target_dg,
    )
    target_ts = (await db.execute(ts_stmt)).scalar_one_or_none()

    # Update the segment
    seg.dg_speaker = target_dg
    seg.speaker_id = target_ts.speaker_id if target_ts else None

    await db.commit()
    return {"ok": True}


@router.get("/{transcript_id}/clip")
async def get_clip(transcript_id: int, start: float = 0, end: float = 10,
                   db: AsyncSession = Depends(get_db)):
    """Extract an audio clip from the original file by time range."""
    stmt = select(Transcript).where(Transcript.id == transcript_id)
    result = await db.execute(stmt)
    transcript = result.scalar_one_or_none()
    if not transcript or not transcript.file_path:
        raise HTTPException(404, "Audio file not found")

    if not os.path.exists(transcript.file_path):
        raise HTTPException(404, "Audio file not found on disk")

    import asyncio
    from pydub import AudioSegment
    audio = await asyncio.to_thread(audio_service.load_audio, transcript.file_path)
    start_ms = max(0, int(start * 1000))
    end_ms = min(len(audio), int(end * 1000))
    clip = audio[start_ms:end_ms]
    clip = clip.set_frame_rate(16000).set_channels(1)

    import io
    buf = io.BytesIO()
    clip.export(buf, format="wav")
    return Response(buf.getvalue(), media_type="audio/wav",
                    headers={"Cache-Control": "public, max-age=3600"})


@router.get("/{transcript_id}/export/{fmt}")
async def export_transcript(transcript_id: int, fmt: str, db: AsyncSession = Depends(get_db)):
    """Export transcript as txt, docx, or pdf."""
    if fmt not in ("txt", "docx", "pdf"):
        raise HTTPException(400, "Format must be txt, docx, or pdf")

    stmt = (
        select(Transcript)
        .options(selectinload(Transcript.segments), selectinload(Transcript.transcript_speakers))
        .where(Transcript.id == transcript_id)
    )
    result = await db.execute(stmt)
    transcript = result.scalar_one_or_none()
    if not transcript:
        raise HTTPException(404, "Transcript not found")

    data = _serialize_transcript_full(transcript)
    safe_title = (transcript.title or "transcript").replace("/", "_")[:60]

    if fmt == "txt":
        content = export_service.export_txt(data)
        return Response(content, media_type="text/plain",
                        headers={"Content-Disposition": f'attachment; filename="{safe_title}.txt"'})
    elif fmt == "docx":
        content = export_service.export_docx(data)
        return Response(content,
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f'attachment; filename="{safe_title}.docx"'})
    else:
        content = export_service.export_pdf(data)
        return Response(content, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{safe_title}.pdf"'})


def _serialize_transcript(t: Transcript) -> dict:
    return {
        "id": t.id,
        "title": t.title,
        "original_filename": t.original_filename,
        "status": t.status,
        "error_message": t.error_message,
        "duration": t.duration,
        "language": t.language,
        "speakers_count": t.speakers_count,
        "confidence": t.confidence,
        "folder_id": t.folder_id,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


def _serialize_transcript_full(t: Transcript) -> dict:
    d = _serialize_transcript(t)
    d["segments"] = [
        {
            "id": s.id,
            "dg_speaker": s.dg_speaker,
            "speaker_id": s.speaker_id,
            "text": s.text,
            "start_time": s.start_time,
            "end_time": s.end_time,
        }
        for s in t.segments
    ]
    d["speaker_mappings"] = [
        {
            "dg_speaker": ts.dg_speaker,
            "speaker_id": ts.speaker_id,
            "speaker_label": ts.speaker_label,
            "confidence": ts.confidence,
            "has_embedding": ts.embedding is not None,
            "audio_sample_path": ts.audio_sample_path,
        }
        for ts in t.transcript_speakers
    ]
    return d
