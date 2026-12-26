"""Every limit and provider name comes from the environment (plan, section 12)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field, fields


def _env(name: str, default):
    return field(default=default, metadata={"env": name})


@dataclass(frozen=True)
class Settings:
    ccp_env: str = _env("CCP_ENV", "prod")

    llm_mode: str = _env("LLM_MODE", "free")
    llm_provider: str = _env("LLM_PROVIDER", "gemini")
    llm_model: str = _env("LLM_MODEL", "")
    llm_fallback_provider: str = _env("LLM_FALLBACK_PROVIDER", "groq")
    llm_fallback_model: str = _env("LLM_FALLBACK_MODEL", "openai/gpt-oss-120b")
    gemini_api_key: str = _env("GEMINI_API_KEY", "")
    groq_api_key: str = _env("GROQ_API_KEY", "")
    # 0 means "no known limit".
    gemini_rpm: int = _env("GEMINI_RPM", 15)
    gemini_rpd: int = _env("GEMINI_RPD", 500)
    gemini_tpm: int = _env("GEMINI_TPM", 0)
    gemini_tpd: int = _env("GEMINI_TPD", 0)
    groq_rpm: int = _env("GROQ_RPM", 10)
    groq_rpd: int = _env("GROQ_RPD", 100)
    groq_tpm: int = _env("GROQ_TPM", 8000)
    groq_tpd: int = _env("GROQ_TPD", 200000)
    llm_safety_margin: float = _env("LLM_SAFETY_MARGIN", 0.9)
    talk_max_context_tokens: int = _env("TALK_MAX_CONTEXT_TOKENS", 4000)
    talk_fallback_context_tokens: int = _env("TALK_FALLBACK_CONTEXT_TOKENS", 2500)
    background_max_context_tokens: int = _env("BACKGROUND_MAX_CONTEXT_TOKENS", 6000)
    talk_max_per_meeting: int = _env("TALK_MAX_PER_MEETING", 60)
    notes_interval_min: float = _env("NOTES_INTERVAL_MIN", 5.0)
    notes_min_new_words: int = _env("NOTES_MIN_NEW_WORDS", 150)
    dev_llm_daily_cap: int = _env("DEV_LLM_DAILY_CAP", 100)
    llm_replay: bool = _env("LLM_REPLAY", False)
    # Google resets daily quotas at midnight Pacific time.
    budget_day_tz: str = _env("BUDGET_DAY_TZ", "America/Los_Angeles")

    azure_speech_key: str = _env("AZURE_SPEECH_KEY", "")
    azure_speech_region: str = _env("AZURE_SPEECH_REGION", "")
    stt_language: str = _env("STT_LANGUAGE", "ur-IN")
    stt_mode: str = _env("STT_MODE", "live")
    stt_max_streams: int = _env("STT_MAX_STREAMS", 1)
    stt_payg: bool = _env("STT_PAYG", False)
    stt_monthly_minutes: float = _env("STT_MONTHLY_MINUTES", 300.0)
    stt_segment_max_s: float = _env("STT_SEGMENT_MAX_S", 15.0)
    stt_segment_gap_ms: int = _env("STT_SEGMENT_GAP_MS", 300)
    stt_queue_max_age_s: float = _env("STT_QUEUE_MAX_AGE_S", 20.0)
    stt_fast_forward: float = _env("STT_FAST_FORWARD", 2.0)

    vad_min_db: float = _env("VAD_MIN_DB", -45.0)
    echo_tail_ms: int = _env("ECHO_TAIL_MS", 500)
    echo_vad_boost_db: float = _env("ECHO_VAD_BOOST_DB", 6.0)
    echo_text_similarity: float = _env("ECHO_TEXT_SIMILARITY", 70.0)
    wake_max_edit_distance: int = _env("WAKE_MAX_EDIT_DISTANCE", 1)
    follow_up_s: float = _env("FOLLOW_UP_S", 10.0)
    barge_ignore_ms: int = _env("BARGE_IGNORE_MS", 250)
    barge_stop_ms: int = _env("BARGE_STOP_MS", 700)
    barge_min_words: int = _env("BARGE_MIN_WORDS", 2)
    barge_duck_level: float = _env("BARGE_DUCK_LEVEL", 0.3)
    filler_after_ms: int = _env("FILLER_AFTER_MS", 700)

    voice_mode: str = _env("VOICE_MODE", "dev")
    tts_replay: bool = _env("TTS_REPLAY", False)
    azure_tts_voice: str = _env("AZURE_TTS_VOICE", "ur-PK-UzmaNeural")
    azure_tts_monthly_chars: int = _env("AZURE_TTS_MONTHLY_CHARS", 500000)
    elevenlabs_api_key: str = _env("ELEVENLABS_API_KEY", "")
    elevenlabs_model: str = _env("ELEVENLABS_MODEL", "eleven_v4_turbo")
    elevenlabs_voice_id: str = _env("ELEVENLABS_VOICE_ID", "")
    elevenlabs_monthly_credits: int = _env("ELEVENLABS_MONTHLY_CREDITS", 10000)
    elevenlabs_max_chars_per_meeting: int = _env("ELEVENLABS_MAX_CHARS_PER_MEETING", 2500)
    elevenlabs_reserve_pct: float = _env("ELEVENLABS_RESERVE_PCT", 10.0)

    showcase_mode: str = _env("SHOWCASE_MODE", "sidecar")
    screencast_fps: int = _env("SCREENCAST_FPS", 12)
    screencast_max_width: int = _env("SCREENCAST_MAX_WIDTH", 1280)

    max_live_meetings: int = _env("MAX_LIVE_MEETINGS", 1)
    max_meeting_minutes: int = _env("MAX_MEETING_MINUTES", 60)
    transcript_keep_days: int = _env("TRANSCRIPT_KEEP_DAYS", 30)

    @property
    def is_dev(self) -> bool:
        return self.ccp_env == "dev"

    @classmethod
    def load(cls, *layers: Mapping[str, object] | None) -> Settings:
        """Read the environment, then apply layers (panel settings, a meeting's config).

        An empty value never overrides: it means "not set here".
        """
        merged: dict[str, object] = dict(os.environ)
        for layer in layers:
            merged.update({k: v for k, v in (layer or {}).items() if v not in ("", None)})
        values = {}
        for f in fields(cls):
            raw = merged.get(f.metadata["env"])
            if raw is None or raw == "":
                continue
            values[f.name] = _cast(raw, type(f.default), f.metadata["env"])
        return cls(**values)


def _cast(raw, kind, name):
    if kind is bool:
        return str(raw).strip().lower() in ("1", "true", "yes", "on")
    try:
        return kind(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a {kind.__name__}, got {raw!r}") from exc


ENV_NAMES = {f.metadata["env"]: type(f.default) for f in fields(Settings)}
SECRET_NAMES = ("GEMINI_API_KEY", "GROQ_API_KEY", "AZURE_SPEECH_KEY", "ELEVENLABS_API_KEY")
