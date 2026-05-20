from typing import Annotated, List, Optional, TypedDict
import operator

from langchain_core.messages import BaseMessage


class AgentState(TypedDict):
    # Core conversation
    user_id: str
    session_id: str
    messages: Annotated[List[BaseMessage], operator.add]

    # Current turn
    user_audio_bytes: Optional[bytes]
    user_text: Optional[str]
    assistant_text: Optional[str]
    assistant_audio_bytes: Optional[bytes]

    # Memory + context
    long_term_memory: Optional[str]
    emotion_context: Optional[str]

    # Control flow
    error: Optional[str]
    should_end: bool
