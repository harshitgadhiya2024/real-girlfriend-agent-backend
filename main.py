from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from api.chat import router as chat_router
from api.history import router as history_router
from api.websocket import voice_chat_websocket
from config import settings
from services.history_service import history_service
from services.memory_service import memory_service
from services.realtime_stt_service import realtime_stt_service
from services.realtime_tts_service import realtime_tts_service
from services.stt_service import stt_service
from utils.logger import logger


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Girlfriend AI Agent")
    await memory_service.create_indexes()
    logger.info("MongoDB indexes created")
    try:
        if await history_service.ping():
            logger.info("Redis connected")
    except Exception:
        logger.warning("Redis not available — history will not persist")
    yield
    logger.info("Shutting down")
    await stt_service.close()
    await realtime_stt_service.close()
    await realtime_tts_service.aclose()


app = FastAPI(title="Girlfriend AI Agent", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.websocket("/ws/voice/{user_id}")
async def ws_voice(websocket: WebSocket, user_id: str):
    await voice_chat_websocket(websocket, user_id)


app.include_router(chat_router, prefix="/api/chat", tags=["chat"])
app.include_router(history_router, prefix="/api/history", tags=["history"])


@app.get("/health")
async def health():
    return {"status": "ok", "model": settings.grok_model}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=settings.app_port, reload=True)
