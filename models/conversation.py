from datetime import datetime

from pydantic import BaseModel, Field


class ConversationTurn(BaseModel):
    user_id: str
    session_id: str
    user_text: str
    assistant_text: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    archived: bool = False
