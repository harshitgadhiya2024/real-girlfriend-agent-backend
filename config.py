from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False)

    # App
    app_name: str = "girlfriend-ai-agent"
    app_port: int = 8100
    app_env: str = "development"
    secret_key: str = Field(default="your-secret-key-here")
    # Voice UX: when false, client only opens the mic for the next utterance after Aria finishes speaking.
    auto_listening: bool = True
    # Reply language: auto=mirror user | en | hi | gu | hinglish (Hindi + natural English mix).
    conversation_language: str = "auto"

    # Grok LLM via evolink.ai
    llm_provider: str = "xai"
    evolink_api_key: str = Field(default="")
    evolink_base_url: str = "https://api.evolink.ai/v1"
    xai_api_key: str = Field(default="")
    xai_base_url: str = "https://api.x.ai/v1"
    grok_model: str = "grok-3"
    llm_temperature: float = 0.85
    llm_max_tokens: int = 300
    llm_presence_penalty: float = 0.75
    llm_frequency_penalty: float = 0.72
    llm_stream_sentence_delimiters: str = ".,!?;:"
    # If the model streams long text without hitting delimiters, flush TTS at a word boundary near this length.
    llm_stream_max_chars_before_flush: int = 48

    # Voice WebSocket latency (STT → LLM → TTS path)
    # Cap Mongo memory lookup so a slow DB never blocks the whole reply.
    voice_memory_search_timeout_sec: float = 0.45
    voice_skip_long_term_memory: bool = False
    # Max LangChain messages (user+assistant pairs) passed to the model on /ws/voice (smaller = faster).
    voice_history_max_messages: int = 12
    # Do not flush TTS on comma/semicolon/colon until the clause is at least this long (avoids tiny clips).
    voice_tts_min_chars_soft_delimiter: int = 20

    # Legacy kie.ai integration (kept for compatibility)
    kie_api_key: str = Field(default="")
    kie_base_url: str = "https://api.kie.ai"
    kie_upload_base_url: str = "https://kieai.redpandaai.co"
    tts_model: str = "eleven_flash_v2_5"
    tts_task_model: str = "elevenlabs/text-to-speech-multilingual-v2"
    tts_voice_id: str = "9BWtsMINqrJLrRacOk9x"
    tts_stability: float = 0.45
    tts_similarity_boost: float = 0.80
    tts_style: float = 0.35
    tts_speed: float = 0.95
    stt_model: str = "elevenlabs/speech-to-text"
    stt_language: str = "en"

    # Realtime provider stack
    deepgram_api_key: str = Field(default="")
    deepgram_base_url: str = "https://api.deepgram.com/v1"
    deepgram_model: str = "nova-3"
    elevenlabs_api_key: str = Field(default="")
    elevenlabs_base_url: str = "https://api.elevenlabs.io/v1"
    elevenlabs_voice_id: str = "9BWtsMINqrJLrRacOk9x"
    # Optional: different ElevenLabs voices per CONVERSATION_LANGUAGE (empty = use elevenlabs_voice_id).
    # Pick IDs from Voice Library — test Gujarati/Hindi samples; multilingual v2 quality varies by voice.
    elevenlabs_voice_id_gu: str = Field(default="")
    elevenlabs_voice_id_hi: str = Field(default="")
    elevenlabs_voice_id_en: str = Field(default="")
    elevenlabs_voice_id_hinglish: str = Field(default="")
    elevenlabs_model_id: str = "eleven_multilingual_v2"
    # ElevenLabs **streaming** TTS accepts speed only in ~0.7–1.2 (slower pacing: use commas in text or clamp in service).
    elevenlabs_voice_speed: float = 0.78
    elevenlabs_voice_stability: float = 0.45
    elevenlabs_voice_similarity_boost: float = 0.85
    elevenlabs_voice_style: float = 0.50
    # Matches official SDK `text_to_speech.stream(..., output_format=...)`.
    elevenlabs_output_format: str = "mp3_22050_32"
    # Send ISO language_code to ElevenLabs (often improves Hindi/Gujarati prosody on multilingual models).
    elevenlabs_send_tts_language_code: bool = True
    # When True and language is Indic, enables apply_language_text_normalization on the stream request.
    elevenlabs_tts_apply_language_normalization: bool = True

    # Realtime WebSocket TTS: sarvam (default) or elevenlabs
    realtime_tts_provider: str = "sarvam"

    sarvam_api_key: str = Field(default="")
    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_tts_model: str = "bulbul:v3"
    sarvam_speaker: str = "ritu"
    sarvam_speaker_gu: str = Field(default="")
    sarvam_speaker_hi: str = Field(default="")
    sarvam_speaker_en: str = Field(default="")
    sarvam_speaker_hinglish: str = Field(default="")
    sarvam_pace: float = 1.0
    sarvam_output_audio_codec: str = "mp3"
    sarvam_speech_sample_rate: str = "24000"
    # http_stream = POST /text-to-speech/stream (binary chunks, lower time-to-first-byte). rest = JSON+base64 /text-to-speech.
    sarvam_tts_transport: str = "http_stream"

    # MongoDB
    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db_name: str = "girlfriend_agent"
    mongodb_conversations_collection: str = "conversations"
    mongodb_users_collection: str = "users"

    # Redis
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_password: str = ""
    redis_db: int = 0
    redis_history_ttl: int = 86400
    redis_max_history_messages: int = 20

    @field_validator("conversation_language", mode="before")
    @classmethod
    def normalize_conversation_language(cls, v: Any) -> str:
        if v is None or (isinstance(v, str) and not str(v).strip()):
            return "auto"
        s = str(v).strip().lower()
        aliases = {
            "gujarati": "gu",
            "gu": "gu",
            "ગુજરાતી": "gu",
            "hindi": "hi",
            "hi": "hi",
            "english": "en",
            "en": "en",
            "auto": "auto",
            "mirror": "auto",
            "detect": "auto",
            "mixed": "auto",
            "hinglish": "hinglish",
            "hinglish-mix": "hinglish",
            "hi-en": "hinglish",
            "gujarati_language": "gu",
            "hindi_language": "hi",
            "english_language": "en",
        }
        out = aliases.get(s, s if s in ("auto", "en", "hi", "gu", "hinglish") else "auto")
        return out  # type: ignore[return-value]

    def deepgram_language_hint(self) -> str | None:
        """Bias STT when conversation is locked to one language (better Gujarati/Hindi accuracy)."""
        return {"gu": "gu", "hi": "hi", "en": "en"}.get(str(self.conversation_language), None)

    @staticmethod
    def _indic_script_counts(text: str) -> tuple[int, int]:
        gu = hi = 0
        for c in text:
            if "\u0A80" <= c <= "\u0AFF":
                gu += 1
            elif "\u0900" <= c <= "\u097F":
                hi += 1
        return gu, hi

    def resolve_sarvam_target_language_code(self, utterance_text: str) -> str:
        """BCP-47 codes for Sarvam bulbul (e.g. gu-IN, hi-IN, en-IN)."""
        lang = str(self.conversation_language).lower()
        if lang == "gu":
            return "gu-IN"
        if lang == "hi":
            return "hi-IN"
        if lang == "en":
            return "en-IN"
        if lang == "hinglish":
            return "hi-IN"
        t = utterance_text or ""
        gu_n, hi_n = self._indic_script_counts(t)
        if gu_n >= 2 and gu_n >= hi_n:
            return "gu-IN"
        if hi_n >= 2 and hi_n > gu_n:
            return "hi-IN"
        letters = sum(1 for c in t if "a" <= c.lower() <= "z")
        if t and letters > len(t) * 0.45 and gu_n < 2 and hi_n < 2:
            return "en-IN"
        return "hi-IN"

    def resolve_sarvam_speaker(self, utterance_text: str) -> str:
        """Sarvam speaker id is lowercase (e.g. shreya, shubh)."""
        base = (self.sarvam_speaker or "shreya").strip().lower()
        lang = str(self.conversation_language).lower()
        if lang == "gu" and (self.sarvam_speaker_gu or "").strip():
            return (self.sarvam_speaker_gu or "").strip().lower()
        if lang == "hi" and (self.sarvam_speaker_hi or "").strip():
            return (self.sarvam_speaker_hi or "").strip().lower()
        if lang == "en" and (self.sarvam_speaker_en or "").strip():
            return (self.sarvam_speaker_en or "").strip().lower()
        if lang == "hinglish" and (self.sarvam_speaker_hinglish or "").strip():
            return (self.sarvam_speaker_hinglish or "").strip().lower()
        if lang in {"auto", "hinglish"}:
            t = utterance_text or ""
            gu_n, hi_n = self._indic_script_counts(t)
            if gu_n >= 2 and gu_n >= hi_n and (self.sarvam_speaker_gu or "").strip():
                return (self.sarvam_speaker_gu or "").strip().lower()
            if hi_n >= 2 and hi_n > gu_n and (self.sarvam_speaker_hi or "").strip():
                return (self.sarvam_speaker_hi or "").strip().lower()
            letters = sum(1 for c in t if "a" <= c.lower() <= "z")
            if t and letters > len(t) * 0.45 and gu_n < 2 and hi_n < 2 and (self.sarvam_speaker_en or "").strip():
                return (self.sarvam_speaker_en or "").strip().lower()
        return base

    def resolve_elevenlabs_voice_id_for_text(self, utterance_text: str) -> str:
        """Pick voice from CONVERSATION_LANGUAGE + optional per-lang IDs; auto mode uses script heuristics."""
        base = (self.elevenlabs_voice_id or "").strip()
        lang = str(self.conversation_language).lower()
        if lang == "gu":
            v = (self.elevenlabs_voice_id_gu or "").strip()
            return v or base
        if lang == "hi":
            v = (self.elevenlabs_voice_id_hi or "").strip()
            return v or base
        if lang == "en":
            v = (self.elevenlabs_voice_id_en or "").strip()
            return v or base
        if lang == "hinglish":
            v = (self.elevenlabs_voice_id_hinglish or self.elevenlabs_voice_id_hi or "").strip()
            return v or base
        # auto — script + optional per-lang voices
        t = utterance_text or ""
        gu_n, hi_n = self._indic_script_counts(t)
        if gu_n >= 2 and gu_n >= hi_n:
            v = (self.elevenlabs_voice_id_gu or "").strip()
            if v:
                return v
        if hi_n >= 2 and hi_n > gu_n:
            v = (self.elevenlabs_voice_id_hi or "").strip()
            if v:
                return v
        letters = sum(1 for c in t if "a" <= c.lower() <= "z")
        if t and letters > len(t) * 0.45 and gu_n < 2 and hi_n < 2:
            v = (self.elevenlabs_voice_id_en or "").strip()
            if v:
                return v
        return base

    def elevenlabs_language_code_allowed_for_model(self, code: str) -> bool:
        """Some models reject certain ISO codes (e.g. multilingual v2 + gu → unsupported_language)."""
        if not code:
            return False
        mid = (self.elevenlabs_model_id or "").strip().lower()
        # Confirmed by API: eleven_multilingual_v2 does not accept language_code 'gu'.
        if mid == "eleven_multilingual_v2" and code == "gu":
            return False
        return True

    def resolve_elevenlabs_language_code_for_text(self, utterance_text: str) -> str | None:
        """ISO 639-1 hint for TTS (omit if disabled, unknown, or not allowed for this model)."""
        if not self.elevenlabs_send_tts_language_code:
            return None
        lang = str(self.conversation_language).lower()
        raw: str | None = None
        if lang == "gu":
            raw = "gu"
        elif lang == "hi":
            raw = "hi"
        elif lang == "en":
            raw = "en"
        elif lang == "hinglish":
            raw = "hi"
        else:
            t = utterance_text or ""
            gu_n, hi_n = self._indic_script_counts(t)
            if gu_n >= 2 and gu_n >= hi_n:
                raw = "gu"
            elif hi_n >= 2 and hi_n > gu_n:
                raw = "hi"
            else:
                letters = sum(1 for c in t if "a" <= c.lower() <= "z")
                if t and letters > len(t) * 0.45 and gu_n < 2 and hi_n < 2:
                    raw = "en"
        if raw and self.elevenlabs_language_code_allowed_for_model(raw):
            return raw
        return None


settings = Settings()
