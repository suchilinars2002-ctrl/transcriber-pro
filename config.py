import os
from dotenv import load_dotenv

load_dotenv()

DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./data/transcriber.db")
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "./uploads")
SPEAKER_SAMPLES_DIR = os.getenv("SPEAKER_SAMPLES_DIR", "./speaker_samples")
SPEAKER_MATCH_THRESHOLD = float(os.getenv("SPEAKER_MATCH_THRESHOLD", "0.35"))
MIN_EMBEDDING_DURATION = float(os.getenv("MIN_EMBEDDING_DURATION", "3.0"))
DEFAULT_LANGUAGE = os.getenv("DEFAULT_LANGUAGE", "ru")
