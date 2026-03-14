from datetime import datetime
from sqlalchemy import Column, Integer, String, Float, Text, LargeBinary, DateTime, ForeignKey, func
from sqlalchemy.orm import relationship
from database import Base


class Speaker(Base):
    __tablename__ = "speakers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    embeddings = relationship("SpeakerEmbedding", back_populates="speaker", cascade="all, delete-orphan")


class SpeakerEmbedding(Base):
    __tablename__ = "speaker_embeddings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    speaker_id = Column(Integer, ForeignKey("speakers.id", ondelete="CASCADE"), nullable=False)
    embedding = Column(LargeBinary, nullable=False)  # numpy array .tobytes()
    audio_sample_path = Column(String(500), nullable=True)
    source_transcript_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=func.now())

    speaker = relationship("Speaker", back_populates="embeddings")


class Folder(Base):
    __tablename__ = "folders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    color = Column(String(20), default="#6366f1")
    created_at = Column(DateTime, default=func.now())

    transcripts = relationship("Transcript", back_populates="folder")


class Transcript(Base):
    __tablename__ = "transcripts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(500), default="")
    original_filename = Column(String(500), default="")
    file_path = Column(String(500), nullable=True)
    status = Column(String(50), default="processing")  # processing | completed | error
    error_message = Column(Text, nullable=True)
    duration = Column(Float, default=0.0)
    language = Column(String(10), default="ru")
    speakers_count = Column(Integer, default=0)
    confidence = Column(Float, default=0.0)
    folder_id = Column(Integer, ForeignKey("folders.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=func.now())

    folder = relationship("Folder", back_populates="transcripts")

    segments = relationship("Segment", back_populates="transcript", cascade="all, delete-orphan",
                            order_by="Segment.start_time")
    transcript_speakers = relationship("TranscriptSpeaker", back_populates="transcript",
                                       cascade="all, delete-orphan")


class Segment(Base):
    __tablename__ = "segments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    transcript_id = Column(Integer, ForeignKey("transcripts.id", ondelete="CASCADE"), nullable=False)
    dg_speaker = Column(Integer, default=0)
    speaker_id = Column(Integer, ForeignKey("speakers.id", ondelete="SET NULL"), nullable=True)
    text = Column(Text, default="")
    start_time = Column(Float, default=0.0)
    end_time = Column(Float, default=0.0)

    transcript = relationship("Transcript", back_populates="segments")


class TranscriptSpeaker(Base):
    """Maps DeepGram speaker number to identified/named speaker per transcript"""
    __tablename__ = "transcript_speakers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    transcript_id = Column(Integer, ForeignKey("transcripts.id", ondelete="CASCADE"), nullable=False)
    dg_speaker = Column(Integer, default=0)
    speaker_id = Column(Integer, ForeignKey("speakers.id", ondelete="SET NULL"), nullable=True)
    speaker_label = Column(String(255), default="")  # display name
    embedding = Column(LargeBinary, nullable=True)
    confidence = Column(Float, default=0.0)
    audio_sample_path = Column(String(500), nullable=True)

    transcript = relationship("Transcript", back_populates="transcript_speakers")
    speaker = relationship("Speaker")
