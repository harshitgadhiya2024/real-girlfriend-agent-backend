from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agent.graph import girlfriend_graph
from agent.state import AgentState

router = APIRouter()


class TextChatRequest(BaseModel):
    user_id: str
    session_id: str
    message: str


@router.post("/text")
async def chat_text(payload: TextChatRequest):
    state: AgentState = {
        "user_id": payload.user_id,
        "session_id": payload.session_id,
        "messages": [],
        "user_audio_bytes": None,
        "user_text": payload.message,
        "assistant_text": None,
        "assistant_audio_bytes": None,
        "long_term_memory": None,
        "emotion_context": None,
        "error": None,
        "should_end": False,
    }
    try:
        out = await girlfriend_graph.ainvoke(state)
        return {"response": out.get("assistant_text", ""), "session_id": payload.session_id}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
