"""Transcriber Pro — transcription with persistent speaker identification."""
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from database import init_db
from routers import transcripts, speakers, folders

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    # Pre-load SpeechBrain model at startup
    logging.info("Loading SpeechBrain speaker encoder...")
    from services.speaker_service import get_encoder
    get_encoder()
    logging.info("Speaker encoder ready.")
    yield


app = FastAPI(title="Transcriber Pro", lifespan=lifespan)
app.include_router(transcripts.router)
app.include_router(speakers.router)
app.include_router(folders.router)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
async def index():
    return FileResponse("static/index.html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
