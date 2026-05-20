import asyncio
import base64
import json
import re
import threading
from typing import TYPE_CHECKING, AsyncGenerator

import httpx

from config import settings
from utils.logger import logger

if TYPE_CHECKING:
    from elevenlabs.client import ElevenLabs

_ELEVENLABS_STREAM_SPEED_MIN = 0.7
_ELEVENLABS_STREAM_SPEED_MAX = 1.2
_SARVAM_MAX_CHARS_REST = 2500
_SARVAM_MAX_CHARS_HTTP_STREAM = 3500
_SARVAM_PACE_MIN = 0.5
_SARVAM_PACE_MAX = 2.0


def _clamp_stream_voice_speed(raw: float) -> float:
    return max(_ELEVENLABS_STREAM_SPEED_MIN, min(_ELEVENLABS_STREAM_SPEED_MAX, float(raw)))


def _clamp_sarvam_pace(raw: float) -> float:
    return max(_SARVAM_PACE_MIN, min(_SARVAM_PACE_MAX, float(raw)))


def _sarvam_sample_rate_hz() -> int:
    try:
        return int(float(str(settings.sarvam_speech_sample_rate).strip()))
    except (ValueError, TypeError):
        return 24000


def _sarvam_use_http_stream_transport() -> bool:
    t = (settings.sarvam_tts_transport or "http_stream").strip().lower()
    return t in ("http_stream", "stream", "streaming")


def _next_chunk(stream_iter):
    try:
        return next(stream_iter)
    except StopIteration:
        return None


def _normalize_text_for_tts(text: str) -> str:
    t = text.strip()
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"!{2,}", "!", t)
    t = re.sub(r"\?{2,}", "?", t)
    t = re.sub(r"\.{4,}", "...", t)
    return t


class RealtimeTTSService:
    """Realtime WebSocket TTS: Sarvam (default, strong Gujarati/Hindi) or ElevenLabs."""

    def __init__(self):
        self._eleven_client: "ElevenLabs | None" = None
        self._sarvam_http: httpx.AsyncClient | None = None
        self._sarvam_http_lock = threading.Lock()

    def _get_elevenlabs_client(self) -> "ElevenLabs":
        if self._eleven_client is not None:
            return self._eleven_client
        from elevenlabs.client import ElevenLabs

        key = (settings.elevenlabs_api_key or "").strip()
        if not key:
            raise RuntimeError("ELEVENLABS_API_KEY not configured")
        self._eleven_client = ElevenLabs(api_key=key)
        return self._eleven_client

    async def aclose(self):
        with self._sarvam_http_lock:
            client = self._sarvam_http
            self._sarvam_http = None
        if client is not None and not client.is_closed:
            await client.aclose()

    async def _sarvam_client(self) -> httpx.AsyncClient:
        if self._sarvam_http is not None and not self._sarvam_http.is_closed:
            return self._sarvam_http
        with self._sarvam_http_lock:
            if self._sarvam_http is None or self._sarvam_http.is_closed:
                self._sarvam_http = httpx.AsyncClient(
                    timeout=httpx.Timeout(45.0, connect=6.0),
                    limits=httpx.Limits(max_keepalive_connections=16, max_connections=16),
                )
            return self._sarvam_http

    async def synthesize_stream(self, text: str) -> AsyncGenerator[bytes, None]:
        normalized = _normalize_text_for_tts(text)
        if not normalized.strip():
            return
        provider = (settings.realtime_tts_provider or "sarvam").strip().lower()
        if provider == "elevenlabs":
            async for chunk in self._synthesize_elevenlabs(normalized):
                yield chunk
        else:
            async for chunk in self._synthesize_sarvam(normalized):
                yield chunk

    async def _synthesize_sarvam(self, normalized_text: str) -> AsyncGenerator[bytes, None]:
        key = (settings.sarvam_api_key or "").strip()
        if not key:
            raise RuntimeError("SARVAM_API_KEY not configured (or set REALTIME_TTS_PROVIDER=elevenlabs)")

        use_stream = _sarvam_use_http_stream_transport()
        max_chars = _SARVAM_MAX_CHARS_HTTP_STREAM if use_stream else _SARVAM_MAX_CHARS_REST

        text = normalized_text
        if len(text) > max_chars:
            logger.warning(
                "Sarvam TTS text truncated",
                original_len=len(text),
                max=max_chars,
                transport="http_stream" if use_stream else "rest",
            )
            text = text[:max_chars]

        target_lang = settings.resolve_sarvam_target_language_code(text)
        speaker = settings.resolve_sarvam_speaker(text)
        payload = {
            "text": text,
            "target_language_code": target_lang,
            "speaker": speaker,
            "model": settings.sarvam_tts_model,
            "output_audio_codec": settings.sarvam_output_audio_codec,
            "pace": _clamp_sarvam_pace(settings.sarvam_pace),
            "speech_sample_rate": _sarvam_sample_rate_hz(),
        }
        headers = {
            "api-subscription-key": key,
            "Content-Type": "application/json",
        }

        if use_stream:
            async for chunk in self._synthesize_sarvam_http_stream(payload, headers):
                yield chunk
        else:
            async for chunk in self._synthesize_sarvam_rest_json(payload, headers):
                yield chunk

    async def _synthesize_sarvam_http_stream(self, payload: dict, headers: dict) -> AsyncGenerator[bytes, None]:
        """Sarvam POST /text-to-speech/stream — binary MP3 (etc.) chunks as they are generated."""
        url = f"{settings.sarvam_base_url.rstrip('/')}/text-to-speech/stream"
        client = await self._sarvam_client()
        async with client.stream("POST", url, json=payload, headers=headers) as response:
            if response.status_code >= 400:
                err_bytes = await response.aread()
                detail = err_bytes.decode("utf-8", errors="replace")[:2000]
                logger.error("Sarvam stream TTS HTTP error", status=response.status_code, detail=detail)
                raise RuntimeError(f"Sarvam stream TTS failed ({response.status_code}): {detail}")
            async for chunk in response.aiter_bytes(chunk_size=4096):
                if chunk:
                    yield chunk

    async def _synthesize_sarvam_rest_json(self, payload: dict, headers: dict) -> AsyncGenerator[bytes, None]:
        """Sarvam POST /text-to-speech — JSON with base64 `audios` (full response before playback)."""
        url = f"{settings.sarvam_base_url.rstrip('/')}/text-to-speech"
        client = await self._sarvam_client()
        response = await client.post(url, json=payload, headers=headers)
        if response.status_code >= 400:
            detail = response.text[:2000]
            logger.error("Sarvam TTS HTTP error", status=response.status_code, detail=detail)
            response.raise_for_status()
        try:
            data = response.json()
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Sarvam TTS invalid JSON: {response.text[:500]}") from exc

        audios = data.get("audios") or []
        if not audios:
            err = data.get("error", {})
            msg = err.get("message", "no audio in response") if isinstance(err, dict) else "no audio"
            raise RuntimeError(f"Sarvam TTS failed: {msg}")

        raw = base64.b64decode("".join(audios))
        chunk_size = 8192
        for i in range(0, len(raw), chunk_size):
            yield raw[i : i + chunk_size]

    async def _synthesize_elevenlabs(self, normalized_text: str) -> AsyncGenerator[bytes, None]:
        from elevenlabs import VoiceSettings

        client = self._get_elevenlabs_client()

        voice_id = settings.resolve_elevenlabs_voice_id_for_text(normalized_text)
        lang_code = settings.resolve_elevenlabs_language_code_for_text(normalized_text)

        voice_settings = VoiceSettings(
            stability=float(settings.elevenlabs_voice_stability),
            similarity_boost=float(settings.elevenlabs_voice_similarity_boost),
            style=float(settings.elevenlabs_voice_style),
            use_speaker_boost=True,
            speed=_clamp_stream_voice_speed(settings.elevenlabs_voice_speed),
        )

        def open_stream():
            extra: dict = {}
            if lang_code:
                extra["language_code"] = lang_code
            if lang_code == "hi" and settings.elevenlabs_tts_apply_language_normalization:
                extra["apply_language_text_normalization"] = True
            return client.text_to_speech.convert_as_stream(
                voice_id,
                text=normalized_text,
                output_format=settings.elevenlabs_output_format,
                model_id=settings.elevenlabs_model_id,
                voice_settings=voice_settings,
                **extra,
            )

        def open_stream_plain():
            return client.text_to_speech.convert_as_stream(
                voice_id,
                text=normalized_text,
                output_format=settings.elevenlabs_output_format,
                model_id=settings.elevenlabs_model_id,
                voice_settings=voice_settings,
            )

        def _lang_retryable(err: str) -> bool:
            e = err.lower()
            return bool(
                lang_code
                and (
                    "language" in e
                    or "unsupported_language" in e
                    or "language_code" in e
                    or "400" in err
                    or "422" in err
                    or "normalization" in e
                )
            )

        try:
            stream = await asyncio.to_thread(open_stream)
        except Exception as exc:
            err = str(exc)
            logger.error(
                "ElevenLabs convert_as_stream failed",
                error=err,
                voice_id=voice_id,
                language_code=lang_code,
            )
            if _lang_retryable(err):
                logger.warning("Retrying ElevenLabs without language hints", voice_id=voice_id)
                stream = await asyncio.to_thread(open_stream_plain)
            else:
                raise

        stream_iter = iter(stream)
        yielded = False
        while True:
            try:
                chunk = await asyncio.to_thread(_next_chunk, stream_iter)
            except Exception as exc:
                err = str(exc)
                if not yielded and lang_code and _lang_retryable(err):
                    logger.warning("ElevenLabs first-chunk error; retrying plain", error=err)
                    stream_iter = iter(await asyncio.to_thread(open_stream_plain))
                    lang_code = None
                    continue
                raise
            if chunk is None:
                break
            yielded = True
            if chunk:
                yield chunk


realtime_tts_service = RealtimeTTSService()
