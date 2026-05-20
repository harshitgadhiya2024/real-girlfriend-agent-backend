from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from services.history_service import history_service
from services.memory_service import memory_service

router = APIRouter()


class ProfilePatchRequest(BaseModel):
    name: str | None = None
    preferences: dict = Field(default_factory=dict)


@router.get("/{user_id}/sessions")
async def get_sessions(user_id: str):
    return await memory_service.get_conversation_sessions(user_id)


@router.get("/{user_id}/session/{session_id}")
async def get_session(user_id: str, session_id: str):
    return await memory_service.get_session_conversation(user_id, session_id)


@router.delete("/{user_id}/session/{session_id}")
async def delete_session(user_id: str, session_id: str):
    try:
        await history_service.clear_session(session_id)
        await memory_service.archive_session(user_id, session_id)
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/{user_id}/profile")
async def get_profile(user_id: str):
    return await memory_service.get_user_profile(user_id) or {"user_id": user_id}


@router.patch("/{user_id}/profile")
async def patch_profile(user_id: str, payload: ProfilePatchRequest):
    profile_data = {}
    if payload.name is not None:
        profile_data["name"] = payload.name
    if payload.preferences:
        profile_data["preferences"] = payload.preferences
    await memory_service.upsert_user_profile(user_id, profile_data)
    return {"ok": True}
