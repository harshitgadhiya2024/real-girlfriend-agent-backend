import httpx

from config import settings


class RealtimeSTTService:
    def __init__(self):
        self.client = httpx.AsyncClient(
            base_url=settings.deepgram_base_url,
            headers={"Authorization": f"Token {settings.deepgram_api_key}"},
            timeout=14.0,
        )

    async def transcribe_bytes(self, audio_bytes: bytes) -> str:
        hint = settings.deepgram_language_hint()
        params_variants = []
        if hint:
            params_variants.append(
                {
                    "model": settings.deepgram_model,
                    "smart_format": "true",
                    "punctuate": "true",
                    "language": hint,
                }
            )
        params_variants.extend(
            [
                {
                    "model": settings.deepgram_model,
                    "smart_format": "true",
                    "punctuate": "true",
                    "detect_language": "true",
                },
                {
                    "model": settings.deepgram_model,
                    "smart_format": "true",
                    "punctuate": "true",
                    "language": "multi",
                },
                {
                    "model": settings.deepgram_model,
                    "smart_format": "true",
                    "punctuate": "true",
                },
            ]
        )

        data = None
        last_error = None
        for params in params_variants:
            try:
                response = await self.client.post(
                    "/listen",
                    params=params,
                    content=audio_bytes,
                    headers={"Content-Type": "audio/webm;codecs=opus"},
                )
                response.raise_for_status()
                data = response.json()
                break
            except httpx.HTTPStatusError as exc:
                last_error = f"{exc} body={exc.response.text}"
                continue

        if data is None:
            raise RuntimeError(f"Deepgram STT failed for all request variants: {last_error}")

        channels = data.get("results", {}).get("channels", [])
        if not channels:
            return ""
        alternatives = channels[0].get("alternatives", [])
        if not alternatives:
            return ""
        return (alternatives[0].get("transcript") or "").strip()

    async def close(self):
        await self.client.aclose()


realtime_stt_service = RealtimeSTTService()
