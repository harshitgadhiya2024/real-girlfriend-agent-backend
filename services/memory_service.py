from datetime import datetime
from typing import Dict, List, Optional

import motor.motor_asyncio

from config import settings


class MemoryService:
    def __init__(self):
        self.client = motor.motor_asyncio.AsyncIOMotorClient(settings.mongodb_uri)
        self.db = self.client[settings.mongodb_db_name]
        self.conversations = self.db[settings.mongodb_conversations_collection]
        self.users = self.db[settings.mongodb_users_collection]

    async def save_conversation_turn(self, user_id: str, session_id: str, user_text: str, assistant_text: str):
        doc = {
            "user_id": user_id,
            "session_id": session_id,
            "user_text": user_text,
            "assistant_text": assistant_text,
            "timestamp": datetime.utcnow(),
            "archived": False,
        }
        await self.conversations.insert_one(doc)

    async def get_conversation_sessions(self, user_id: str) -> List[Dict]:
        pipeline = [
            {"$match": {"user_id": user_id, "archived": {"$ne": True}}},
            {"$sort": {"timestamp": 1}},
            {
                "$group": {
                    "_id": "$session_id",
                    "last_message": {"$last": "$user_text"},
                    "last_at": {"$last": "$timestamp"},
                    "message_count": {"$sum": 1},
                }
            },
            {"$sort": {"last_at": -1}},
            {"$limit": 20},
        ]
        result = []
        async for doc in self.conversations.aggregate(pipeline):
            result.append(doc)
        return result

    async def get_session_conversation(self, user_id: str, session_id: str) -> List[Dict]:
        cursor = self.conversations.find(
            {"user_id": user_id, "session_id": session_id, "archived": {"$ne": True}},
            {"_id": 0},
            sort=[("timestamp", 1)],
        )
        docs = []
        async for doc in cursor:
            docs.append(doc)
        return docs

    async def archive_session(self, user_id: str, session_id: str):
        await self.conversations.update_many(
            {"user_id": user_id, "session_id": session_id},
            {"$set": {"archived": True, "archived_at": datetime.utcnow()}},
        )

    async def search_relevant_memory(self, user_id: str, query: str) -> str:
        words = [w for w in query.lower().split() if len(w) > 3]
        if not words:
            return ""
        search_conditions = [{"user_text": {"$regex": word, "$options": "i"}} for word in words[:5]]
        cursor = self.conversations.find(
            {"user_id": user_id, "$or": search_conditions, "archived": {"$ne": True}},
            {"user_text": 1, "assistant_text": 1, "timestamp": 1},
            sort=[("timestamp", -1)],
            limit=3,
        )
        memories = []
        async for doc in cursor:
            ts = doc["timestamp"].strftime("%B %d")
            memories.append(
                f'[{ts}] User said: "{doc["user_text"]}" | You responded: "{doc["assistant_text"]}"'
            )
        return "\n".join(memories) if memories else ""

    async def upsert_user_profile(self, user_id: str, profile_data: dict):
        await self.users.update_one(
            {"user_id": user_id},
            {
                "$set": {**profile_data, "updated_at": datetime.utcnow()},
                "$setOnInsert": {"created_at": datetime.utcnow()},
            },
            upsert=True,
        )

    async def get_user_profile(self, user_id: str) -> Optional[Dict]:
        return await self.users.find_one({"user_id": user_id}, {"_id": 0})

    async def create_indexes(self):
        await self.conversations.create_index([("user_id", 1), ("timestamp", -1)])
        await self.conversations.create_index([("session_id", 1)])
        await self.users.create_index([("user_id", 1)], unique=True)


memory_service = MemoryService()
