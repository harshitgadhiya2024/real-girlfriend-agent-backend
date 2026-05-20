import asyncio
import json
from typing import AsyncGenerator

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from config import settings


class TTSService:
    def __init__(self):
        self.headers = {
            "Authorization": f"Bearer {settings.kie_api_key}",
            "Content-Type": "application/json",
        }
        self.client = httpx.AsyncClient(
            base_url=settings.kie_base_url,
            headers=self.headers,
            timeout=30.0,
        )

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=4))
    async def synthesize(self, text: str) -> bytes:
        payload = {
            "model": settings.tts_task_model,
            "input": {
                "text": text,
                "voice": settings.tts_voice_id,
                "stability": settings.tts_stability,
                "similarity_boost": settings.tts_similarity_boost,
                "style": settings.tts_style,
                "speed": settings.tts_speed,
                "language_code": settings.stt_language,
            },
        }
        task_id = await self._submit_task(payload)
        result = await self._wait_for_result(task_id)
        audio_url = self._extract_audio_url(result)
        return await self._download_audio(audio_url)

    async def synthesize_streaming(self, text: str) -> AsyncGenerator[bytes, None]:
        # KIE job API is task-based; emulate streaming by chunking final audio bytes.
        audio = await self.synthesize(text)
        chunk_size = 4096
        for i in range(0, len(audio), chunk_size):
            yield audio[i : i + chunk_size]

    async def _submit_task(self, payload: dict) -> str:
        response = await self.client.post("/api/v1/jobs/createTask", json=payload)
        response.raise_for_status()
        data = response.json()
        task_id = ((data.get("data") or {}).get("taskId")) or data.get("taskId")
        if not task_id:
            raise RuntimeError(f"TTS submit failed, taskId missing: {data}")
        return task_id

    async def _wait_for_result(self, task_id: str) -> dict:
        for _ in range(45):
            response = await self.client.get("/api/v1/jobs/recordInfo", params={"taskId": task_id})
            response.raise_for_status()
            data = response.json().get("data", {})
            state = data.get("state")
            if state == "success":
                return data
            if state == "fail":
                raise RuntimeError(f"TTS task failed: {data.get('failMsg') or 'unknown'}")
            await asyncio.sleep(1.0)
        raise TimeoutError("TTS generation timed out")

    def _extract_audio_url(self, task_data: dict) -> str:
        result_json = task_data.get("resultJson")
        parsed = {}
        if isinstance(result_json, str) and result_json.strip():
            parsed = json.loads(result_json)
        elif isinstance(result_json, dict):
            parsed = result_json

        if isinstance(parsed, dict):
            result_urls = parsed.get("resultUrls")
            if isinstance(result_urls, list) and result_urls:
                return result_urls[0]
            for key in ("audio_url", "url", "downloadUrl"):
                val = parsed.get(key)
                if isinstance(val, str) and val:
                    return val
        raise RuntimeError(f"TTS success but audio URL missing: {task_data}")

    async def _download_audio(self, audio_url: str) -> bytes:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(audio_url)
            response.raise_for_status()
            return response.content


tts_service = TTSService()
