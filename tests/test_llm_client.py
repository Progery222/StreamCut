"""LLM routing: analyzer/post_generator must go through settings.llm_base_url/llm_api_key
when set (OpenRouter etc.), falling back to plain OpenAI when they're empty, and must
never let a single malformed moment or an empty model response fail the whole job.
"""

import asyncio
import json

from config import settings
from models.schemas import TranscriptSegment
from services.analyzer import MomentAnalyzer
from services.post_generator import PostGenerator


def test_llm_base_url_and_key_used_when_set(monkeypatch):
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    monkeypatch.setattr(settings, "llm_base_url", "https://openrouter.ai/api/v1", raising=False)
    monkeypatch.setattr(settings, "llm_api_key", "or-test", raising=False)

    analyzer = MomentAnalyzer()
    post_generator = PostGenerator()

    assert str(analyzer.client.base_url).startswith("https://openrouter.ai/api/v1")
    assert analyzer.client.api_key == "or-test"
    assert str(post_generator.client.base_url).startswith("https://openrouter.ai/api/v1")
    assert post_generator.client.api_key == "or-test"


def test_llm_key_falls_back_to_openai_api_key_when_unset(monkeypatch):
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    monkeypatch.setattr(settings, "llm_base_url", "", raising=False)
    monkeypatch.setattr(settings, "llm_api_key", "", raising=False)

    analyzer = MomentAnalyzer()

    assert analyzer.client.api_key == settings.openai_api_key


def test_call_openai_sends_configured_model_and_max_tokens(monkeypatch):
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    monkeypatch.setattr(settings, "analyzer_openai_model", "openai/gpt-6-luna", raising=False)
    analyzer = MomentAnalyzer()
    captured = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        from types import SimpleNamespace

        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])

    monkeypatch.setattr(analyzer.client.chat.completions, "create", fake_create)

    asyncio.run(analyzer._call_openai("hello"))

    assert captured["model"] == "openai/gpt-6-luna"
    assert captured["max_tokens"] == 16000


def test_call_openai_none_content_returns_empty_string(monkeypatch):
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    analyzer = MomentAnalyzer()

    async def fake_create(**_kwargs):
        from types import SimpleNamespace

        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=None))])

    monkeypatch.setattr(analyzer.client.chat.completions, "create", fake_create)

    result = asyncio.run(analyzer._call_openai("hello"))

    assert result == ""


def test_malformed_moment_is_skipped_not_raised(monkeypatch):
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    analyzer = MomentAnalyzer()

    async def fake_analyze_chunked(*_args, **_kwargs):
        return json.dumps(
            {
                "moments": [
                    {"start": "12:34", "end": 40, "title": "bad", "description": "", "score": 7},
                    {"start": 0, "end": 50, "title": "good", "description": "", "score": 7},
                ]
            }
        )

    monkeypatch.setattr(analyzer, "_analyze_chunked", fake_analyze_chunked)

    segments = [TranscriptSegment(start=0, end=100, text="word " * 40, no_speech_prob=0.0)]

    moments = asyncio.run(analyzer.analyze(segments=segments, max_moments=5, min_duration=15, max_duration=90))

    assert len(moments) == 1
    assert moments[0].title == "good"
