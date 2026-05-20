import asyncio
from typing import Any, Dict

from langchain_core.messages import AIMessage

from agent.prompts import build_messages_with_memory
from agent.state import AgentState
from services.history_service import history_service
from services.llm_service import llm_service
from services.memory_service import memory_service
from services.stt_service import stt_service
from services.tts_service import tts_service


async def transcribe_audio_node(state: AgentState) -> Dict[str, Any]:
    try:
        audio = state.get("user_audio_bytes")
        if not audio:
            return {"user_text": state.get("user_text")}
        text = await stt_service.transcribe(audio)
        return {"user_text": text}
    except Exception as exc:
        return {"error": f"transcribe_error: {exc}"}


async def load_memory_node(state: AgentState) -> Dict[str, Any]:
    try:
        user_id = state["user_id"]
        session_id = state["session_id"]
        user_text = state.get("user_text") or ""

        memory = await memory_service.search_relevant_memory(user_id, user_text) if user_text else ""
        history_msgs = await history_service.get_history_as_langchain(session_id)
        messages = build_messages_with_memory(history_msgs, memory, user_text)
        return {"long_term_memory": memory, "messages": messages}
    except Exception as exc:
        return {"error": f"load_memory_error: {exc}"}


async def generate_response_node(state: AgentState) -> Dict[str, Any]:
    try:
        if state.get("error"):
            return {"assistant_text": None}
        messages = state.get("messages", [])
        assistant_text = await llm_service.chat(messages)
        return {"assistant_text": assistant_text}
    except Exception as exc:
        return {"error": f"generate_response_error: {exc}"}


async def save_history_node(state: AgentState) -> Dict[str, Any]:
    try:
        session_id = state["session_id"]
        user_id = state["user_id"]
        user_text = state.get("user_text") or ""
        assistant_text = state.get("assistant_text") or ""

        if user_text:
            await history_service.add_message(session_id, "user", user_text)
        if assistant_text:
            await history_service.add_message(session_id, "assistant", assistant_text)
        if user_text and assistant_text:
            asyncio.create_task(
                memory_service.save_conversation_turn(user_id, session_id, user_text, assistant_text)
            )
        return {"should_end": state.get("should_end", False)}
    except Exception as exc:
        return {"error": f"save_history_error: {exc}"}


async def synthesize_speech_node(state: AgentState) -> Dict[str, Any]:
    try:
        text = state.get("assistant_text") or ""
        if not text:
            return {"assistant_audio_bytes": None}
        audio_bytes = await tts_service.synthesize(text)
        return {"assistant_audio_bytes": audio_bytes}
    except Exception as exc:
        return {"error": f"synthesize_error: {exc}"}


async def handle_error_node(state: AgentState) -> Dict[str, Any]:
    err = state.get("error") or "unknown_error"
    fallback = "Hey, I am here with you. I had a tiny glitch, can you say that again, baby?"
    audio_bytes = None
    try:
        audio_bytes = await tts_service.synthesize(fallback)
    except Exception:
        audio_bytes = None
    return {
        "assistant_text": fallback,
        "assistant_audio_bytes": audio_bytes,
        "error": err,
        "messages": state.get("messages", []) + [AIMessage(content=fallback)],
    }
