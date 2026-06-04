"""Audio transcription must never silently fall back to the PAID OpenAI Whisper API.

Desired chain: local faster-whisper -> Groq -> fail. OpenAI is opt-in only.
"""

from config import settings
from services.transcriber import AudioTranscriber


def _configure(monkeypatch, **overrides):
    defaults = {
        "transcription_provider": "local",
        "transcription_fallback_provider": "groq",
        "groq_api_key": "gk-test",
        "openai_api_key": "sk-test",
        "transcription_allow_openai_fallback": False,
    }
    defaults.update(overrides)
    for key, value in defaults.items():
        monkeypatch.setattr(settings, key, value, raising=False)


def test_no_openai_fallback_by_default(monkeypatch):
    _configure(monkeypatch)
    t = AudioTranscriber()
    assert t.provider == "groq"  # primary API client is Groq, not OpenAI
    assert bool(t._has_openai_fallback) is False
    assert not hasattr(t, "_fallback_client")


def test_openai_fallback_only_when_explicitly_allowed(monkeypatch):
    _configure(monkeypatch, transcription_allow_openai_fallback=True)
    t = AudioTranscriber()
    assert bool(t._has_openai_fallback) is True
    assert hasattr(t, "_fallback_client")


def test_no_openai_fallback_even_when_allowed_without_groq(monkeypatch):
    # If Groq isn't the provider, the OpenAI secondary fallback path stays off.
    _configure(monkeypatch, transcription_fallback_provider="openai", transcription_allow_openai_fallback=True)
    t = AudioTranscriber()
    assert t.provider == "openai"
    assert bool(t._has_openai_fallback) is False
