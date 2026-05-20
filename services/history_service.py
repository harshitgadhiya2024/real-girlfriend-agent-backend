import json
from datetime import datetime
from typing import Dict, List, Optional

import redis.asyncio as redis

from config import settings


class HistoryService:
    def __init__(self):
        self.client = redis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            password=settings.redis_password or None,
            db=settings.redis_db,
            decode_responses=True,
        )

    def _session_key(self, session_id: str) -> str:
        return f"history:{session_id}"

    async def add_message(self, session_id: str, role: str, content: str):
        key = self._session_key(session_id)
        message = json.dumps(
            {"role": role, "content": content, "timestamp": datetime.utcnow().isoformat()}
        )
        await self.client.rpush(key, message)
        await self.client.ltrim(key, -settings.redis_max_history_messages, -1)
        await self.client.expire(key, settings.redis_history_ttl)

    async def get_history(self, session_id: str) -> List[Dict]:
        key = self._session_key(session_id)
        messages = await self.client.lrange(key, 0, -1)
        return [json.loads(m) for m in messages]

    async def get_history_as_langchain(self, session_id: str, max_messages: Optional[int] = None):
        from langchain_core.messages import AIMessage, HumanMessage

        history = await self.get_history(session_id)
        messages = []
        for msg in history:
            if msg["role"] == "user":
                messages.append(HumanMessage(content=msg["content"]))
            elif msg["role"] == "assistant":
                messages.append(AIMessage(content=msg["content"]))
        if max_messages is not None and len(messages) > max_messages:
            messages = messages[-max_messages:]
        return messages

    async def clear_session(self, session_id: str):
        await self.client.delete(self._session_key(session_id))

    async def ping(self) -> bool:
        return bool(await self.client.ping())


history_service = HistoryService()
