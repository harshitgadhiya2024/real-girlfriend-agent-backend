import asyncio
import base64
import json
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from config import settings


class STTService:
    def __init__(self):
        self.client = httpx.AsyncClient(
            base_url=settings.kie_base_url,
            headers={
                "Authorization": f"Bearer {settings.kie_api_key}",
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )
        self.upload_client = httpx.AsyncClient(
            base_url=settings.kie_upload_base_url,
            headers={
                "Authorization": f"Bearer {settings.kie_api_key}",
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=4))
    async def transcribe(self, audio_bytes: bytes, language: str = None) -> str:
        lang = language or settings.stt_language
        audio_url = await self._upload_audio(audio_bytes)
        payload = {
            "model": settings.stt_model,
            "input": {
                "audio_url": audio_url,
                "language_code": lang,
                "tag_audio_events": False,
                "diarize": False,
            },
        }

        task_id = await self._submit_task(payload)

        for _ in range(30):
            await asyncio.sleep(1.0)
            data = await self._poll_task(task_id)

            state = data.get("state")
            if state == "success":
                return self._extract_text(data)
            if state == "fail":
                raise RuntimeError(f"STT task failed: {data.get('failMsg') or data.get('msg', 'unknown')}")
        raise TimeoutError("STT transcription timed out after 30 seconds")

    async def _submit_task(self, payload: dict) -> str:
        response = await self.client.post("/api/v1/jobs/createTask", json=payload)
        response.raise_for_status()
        data = response.json()
        task_id = ((data.get("data") or {}).get("taskId")) or data.get("taskId")
        if not task_id:
            raise RuntimeError(f"STT submit failed, taskId missing: {data}")
        return task_id

    async def _poll_task(self, task_id: str) -> dict:
        response = await self.client.get("/api/v1/jobs/recordInfo", params={"taskId": task_id})
        response.raise_for_status()
        data = response.json()
        return data.get("data", data)

    async def _upload_audio(self, audio_bytes: bytes) -> str:
        # KIE STT expects audio_url, so upload audio bytes first via file-upload API.
        audio_b64 = base64.b64encode(audio_bytes).decode("utf-8")
        payload = {
            "base64Data": f"data:audio/webm;base64,{audio_b64}",
            "uploadPath": "voice-agent/audio",
            "fileName": "mic-input.webm",
        }
        response = await self.upload_client.post("/api/file-base64-upload", json=payload)
        response.raise_for_status()
        data = response.json()
        file_data = data.get("data", {})
        audio_url = (
            file_data.get("fileUrl")
            or file_data.get("downloadUrl")
            or file_data.get("url")
            or file_data.get("file_url")
            or data.get("fileUrl")
            or data.get("downloadUrl")
            or data.get("url")
        )
        if not audio_url:
            raise RuntimeError(f"KIE upload missing file URL: {data}")
        return audio_url

    def _extract_text(self, task_data: dict) -> str:
        result_json: Any = task_data.get("resultJson")
        parsed: Any = {}
        if isinstance(result_json, str) and result_json.strip():
            try:
                parsed = json.loads(result_json)
            except json.JSONDecodeError:
                parsed = {"text": result_json}
        elif isinstance(result_json, dict):
            parsed = result_json

        for key in ("text", "transcript", "content"):
            value = parsed.get(key) if isinstance(parsed, dict) else None
            if isinstance(value, str) and value.strip():
                return value.strip()

        result_object = parsed.get("resultObject") if isinstance(parsed, dict) else None
        if isinstance(result_object, dict):
            for key in ("text", "transcript", "content"):
                value = result_object.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()

        raise RuntimeError(f"STT success but transcript not found: {task_data}")

    async def transcribe_streaming_deepgram(self, audio_stream) -> str:
        return ""

    async def close(self):
        await self.client.aclose()
        await self.upload_client.aclose()


stt_service = STTService()
