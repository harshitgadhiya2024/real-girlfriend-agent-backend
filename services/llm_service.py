from typing import List

from langchain_core.messages import BaseMessage
from langchain_openai import ChatOpenAI

from config import settings


class LLMService:
    def __init__(self):
        use_xai = bool(settings.xai_api_key) and settings.llm_provider.lower() == "xai"
        api_key = settings.xai_api_key if use_xai else settings.evolink_api_key
        base_url = settings.xai_base_url if use_xai else settings.evolink_base_url

        # xAI's grok-3 rejects presence_penalty / frequency_penalty; only send them to OpenAI-compatible
        # providers that accept them (e.g. evolink.ai proxying OpenAI/GPT-class models).
        penalties: dict = {}
        if not use_xai:
            penalties = {
                "presence_penalty": settings.llm_presence_penalty,
                "frequency_penalty": settings.llm_frequency_penalty,
            }
        self.llm = ChatOpenAI(
            model=settings.grok_model,
            api_key=api_key,
            base_url=base_url,
            temperature=settings.llm_temperature,
            max_tokens=settings.llm_max_tokens,
            streaming=False,
            timeout=45.0,
            **penalties,
        )
        self.llm_streaming = ChatOpenAI(
            model=settings.grok_model,
            api_key=api_key,
            base_url=base_url,
            temperature=settings.llm_temperature,
            max_tokens=settings.llm_max_tokens,
            streaming=True,
            timeout=45.0,
            max_retries=1,
            **penalties,
        )

    async def chat(self, messages: List[BaseMessage]) -> str:
        response = await self.llm.ainvoke(messages)
        content = response.content
        if isinstance(content, str):
            return content.strip()
        return str(content).strip()

    async def chat_streaming(self, messages: List[BaseMessage]):
        async for chunk in self.llm_streaming.astream(messages):
            if chunk.content:
                yield chunk.content


llm_service = LLMService()
