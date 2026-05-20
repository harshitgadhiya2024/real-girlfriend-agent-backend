import asyncio
import base64
import random
import uuid
from collections import defaultdict
from typing import Optional, Tuple

from fastapi import WebSocket, WebSocketDisconnect

from langchain_core.messages import HumanMessage, SystemMessage

from agent.prompts import build_messages_with_memory, build_stt_unclear_fallback_system_prompt
from config import settings
from services.history_service import history_service
from services.llm_service import llm_service
from services.memory_service import memory_service
from services.realtime_stt_service import realtime_stt_service
from services.realtime_tts_service import realtime_tts_service
from utils.logger import logger

# WebM/opus chunks smaller than this are usually noise/VAD glitches; skip apology TTS to avoid repeating it.
_EMPTY_STT_MIN_AUDIO_BYTES = 4000

def _stream_tts_delimiter_chars() -> set[str]:
    raw = (settings.llm_stream_sentence_delimiters or ".!?").strip()
    chars = set(raw) if raw else {".", "!", "?"}
    for c in ("\n", "।", "॥"):
        chars.add(c)
    return chars


def _ts_flushable(buf: str, delimiters: set[str]) -> bool:
    """True if we should send this buffer to TTS now (avoid tiny comma-only clips)."""
    if not buf or buf[-1] not in delimiters:
        return False
    t = buf.strip()
    if len(t) < 4:
        return False
    last = buf[-1]
    soft = {",", ";", ":"}
    if last in soft and len(t) < int(settings.voice_tts_min_chars_soft_delimiter):
        return False
    return True


def _maybe_flush_long_buffer(buf: str, max_chars: int) -> Tuple[str, Optional[str]]:
    """If buf is long without a sentence delimiter, split at last space in the first max_chars."""
    if len(buf) < max_chars:
        return buf, None
    prefix = buf[:max_chars]
    cut = prefix.rfind(" ")
    if cut < 12:
        if len(buf) >= max_chars + 36:
            part = buf[:max_chars].strip()
            rest = buf[max_chars:]
            if len(part) > 2:
                return rest, part
        return buf, None
    part = buf[: cut + 1].strip()
    rest = buf[cut + 1 :]
    if len(part) > 2:
        return rest, part
    return buf, None


_EMPTY_TRANSCRIPT_FALLBACKS = (
    "I could not catch that clearly, jaan. Can you say that once more, slowly?",
    "Hmm, that did not come through on my side. Once more for me, sweetheart?",
    "Sorry love, I got silence or garbled audio. Repeat that a bit louder?",
)


async def _generate_audio_unclear_fallback(session_id: str, user_id: str) -> str:
    """LLM line matching user's language + chat vibe; static fallbacks if model fails."""
    history = await history_service.get_history(session_id)
    if not history:
        try:
            mongo_turns = await memory_service.get_session_conversation(user_id, session_id)
            history = []
            for doc in mongo_turns[-12:]:
                if doc.get("user_text"):
                    history.append({"role": "user", "content": doc["user_text"]})
                if doc.get("assistant_text"):
                    history.append({"role": "assistant", "content": doc["assistant_text"]})
        except Exception as exc:
            logger.warning("Fallback: could not load mongo transcript", error=str(exc))

    recent = history[-14:] if history else []
    if recent:
        excerpt = "\n".join(
            f'{m["role"]}: {(m.get("content") or "")[:600]}' for m in recent
        )
        human_body = f"Recent conversation (oldest first in excerpt):\n{excerpt}"
    else:
        human_body = "No prior messages in this session."

    messages = [
        SystemMessage(content=build_stt_unclear_fallback_system_prompt()),
        HumanMessage(content=human_body),
    ]
    try:
        raw = await llm_service.chat(messages)
        line = (raw or "").strip().strip('"').strip("'").split("\n")[0].strip()
        if len(line) >= 8:
            return line
    except Exception as exc:
        logger.warning("Empty-STT fallback LLM failed", error=str(exc), session_id=session_id)
    return random.choice(_EMPTY_TRANSCRIPT_FALLBACKS)


async def voice_chat_websocket(websocket: WebSocket, user_id: str = "default"):
    await websocket.accept()
    await websocket.send_json(
        {
            "type": "server_config",
            "auto_listening": settings.auto_listening,
            "conversation_language": settings.conversation_language,
        }
    )
    session_id = str(uuid.uuid4())
    logger.info("WebSocket connected", user_id=user_id, session_id=session_id)
    stream_buffers = defaultdict(bytearray)
    is_processing = False

    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")
            session_id = data.get("session_id", session_id)

            if msg_type == "start_stream":
                stream_buffers[session_id] = bytearray()
                await websocket.send_json({"type": "stream_ack", "session_id": session_id})
                continue

            if msg_type == "audio_frame":
                if is_processing:
                    continue
                frame = base64.b64decode(data["data"])
                stream_buffers[session_id].extend(frame)
                continue

            if msg_type == "end_stream":
                if is_processing:
                    await websocket.send_json({"type": "error", "message": "Still processing previous turn"})
                    continue
                is_processing = True
                audio_bytes = bytes(stream_buffers[session_id])
                stream_buffers[session_id] = bytearray()
                await _process_turn(websocket, user_id, session_id, audio_bytes=audio_bytes, user_text=None)
                is_processing = False
                continue

            if msg_type == "text":
                if is_processing:
                    await websocket.send_json({"type": "error", "message": "Still processing previous turn"})
                    continue
                is_processing = True
                await _process_turn(
                    websocket,
                    user_id,
                    session_id,
                    audio_bytes=None,
                    user_text=(data.get("data") or "").strip(),
                )
                is_processing = False
                continue

            if msg_type == "interrupt":
                is_processing = False
                await websocket.send_json({"type": "interrupted"})
                continue

            await websocket.send_json({"type": "error", "message": "Unknown message type"})
    except WebSocketDisconnect:
        logger.info("WebSocket disconnected", user_id=user_id, session_id=session_id)
    except Exception as exc:
        logger.error("WebSocket error", error=str(exc))
        try:
            await websocket.send_json({"type": "error", "message": str(exc)})
        except Exception:
            pass


async def _process_turn(
    websocket: WebSocket,
    user_id: str,
    session_id: str,
    audio_bytes: bytes | None,
    user_text: str | None,
):
    try:
        if audio_bytes:
            await websocket.send_json({"type": "stage", "name": "transcribing"})
            user_text = await realtime_stt_service.transcribe_bytes(audio_bytes)
            await websocket.send_json({"type": "final_transcript", "text": user_text})
            if not (user_text or "").strip():
                if len(audio_bytes) < _EMPTY_STT_MIN_AUDIO_BYTES:
                    logger.warning(
                        "Empty STT skipped (blob too small, likely stray segment)",
                        session_id=session_id,
                        bytes=len(audio_bytes),
                    )
                    await websocket.send_json({"type": "turn_end"})
                    return
                fallback = await _generate_audio_unclear_fallback(session_id, user_id)
                logger.warning(
                    "Empty STT transcript; contextual fallback spoken",
                    session_id=session_id,
                    bytes=len(audio_bytes),
                )
                await _stream_sentence_tts(websocket, fallback)
                await websocket.send_json(
                    {"type": "audio_complete", "text": fallback, "session_id": session_id}
                )
                await websocket.send_json({"type": "turn_end"})
                return
        elif user_text:
            await websocket.send_json({"type": "final_transcript", "text": user_text})
        else:
            await websocket.send_json({"type": "error", "message": "No input received"})
            return

        async def _voice_memory() -> str:
            if settings.voice_skip_long_term_memory:
                return ""
            try:
                return await asyncio.wait_for(
                    memory_service.search_relevant_memory(user_id, user_text),
                    timeout=float(settings.voice_memory_search_timeout_sec),
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "Voice path: memory search timed out",
                    timeout_sec=settings.voice_memory_search_timeout_sec,
                    session_id=session_id,
                )
                return ""
            except Exception as exc:
                logger.warning("Voice path: memory search failed", error=str(exc), session_id=session_id)
                return ""

        memory, history_msgs = await asyncio.gather(
            _voice_memory(),
            history_service.get_history_as_langchain(
                session_id, max_messages=int(settings.voice_history_max_messages)
            ),
        )
        messages = build_messages_with_memory(history_msgs, memory, user_text)

        await websocket.send_json({"type": "stage", "name": "generating"})
        assistant_text = ""
        sentence_buf = ""
        delimiters = _stream_tts_delimiter_chars()
        max_flush = max(28, int(settings.llm_stream_max_chars_before_flush))

        # Queue TTS so the LLM can keep receiving tokens while Sarvam synthesizes the previous sentence.
        tts_queue: asyncio.Queue[Optional[str]] = asyncio.Queue()

        async def _tts_worker():
            while True:
                seg = await tts_queue.get()
                if seg is None:
                    return
                await _stream_sentence_tts(websocket, seg)

        tts_task = asyncio.create_task(_tts_worker())
        try:
            async for token in llm_service.chat_streaming(messages):
                assistant_text += token
                sentence_buf += token
                await websocket.send_json({"type": "assistant_token", "token": token})
                while True:
                    did_flush = False
                    if sentence_buf and _ts_flushable(sentence_buf, delimiters):
                        await tts_queue.put(sentence_buf.strip())
                        sentence_buf = ""
                        did_flush = True
                    else:
                        kept, part = _maybe_flush_long_buffer(sentence_buf, max_flush)
                        sentence_buf = kept
                        if part:
                            await tts_queue.put(part)
                            did_flush = True
                    if not did_flush:
                        break

            if sentence_buf.strip():
                await tts_queue.put(sentence_buf.strip())
        finally:
            await tts_queue.put(None)
            await tts_task

        await history_service.add_message(session_id, "user", user_text)
        await history_service.add_message(session_id, "assistant", assistant_text.strip())
        await memory_service.save_conversation_turn(user_id, session_id, user_text, assistant_text.strip())

        await websocket.send_json(
            {"type": "audio_complete", "text": assistant_text.strip(), "session_id": session_id}
        )
        await websocket.send_json({"type": "turn_end"})
    except Exception as exc:
        logger.error("Realtime pipeline error", error=str(exc), session_id=session_id)
        await websocket.send_json({"type": "error", "message": str(exc)})


async def _stream_sentence_tts(websocket: WebSocket, sentence: str):
    text = sentence.strip()
    if not text:
        return
    await websocket.send_json({"type": "assistant_sentence", "text": text})
    await websocket.send_json({"type": "stage", "name": "speaking"})
    async for audio_chunk in realtime_tts_service.synthesize_stream(text):
        await websocket.send_json({"type": "audio_chunk", "data": base64.b64encode(audio_chunk).decode("utf-8")})
    await websocket.send_json({"type": "sentence_audio_done"})
