"""LLM routing: analyzer/post_generator must go through settings.llm_base_url/llm_api_key
when set (OpenRouter etc.), falling back to plain OpenAI when they're empty, and must
never let a single malformed moment or an empty model response fail the whole job.
"""

import asyncio
import json

import pytest
from config import settings
from models.schemas import TranscriptSegment
from services.analyzer import MomentAnalyzer
from services.openai_http import chat_client_credentials
from services.post_generator import PostGenerator


async def _no_more_moments(_prompt: str) -> str:
    """Stub for MomentAnalyzer._call_provider: a network-free "found nothing new" response,
    for tests whose single kept moment is below the target and would otherwise make
    analyze() try to top up via a real (unmocked) provider call."""
    return '{"moments": []}'


def test_credentials_pair_set_uses_llm_base_url_and_key(monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "https://openrouter.ai/api/v1", raising=False)
    monkeypatch.setattr(settings, "llm_api_key", "or-test", raising=False)

    api_key, base_url = chat_client_credentials()

    assert api_key == "or-test"
    assert base_url == "https://openrouter.ai/api/v1"


def test_credentials_key_without_base_url_uses_openai_key(monkeypatch):
    # Real current prod state: LLM_API_KEY is already set in Coolify, LLM_BASE_URL isn't yet.
    # The stray OpenRouter key must never be sent to OpenAI's endpoint.
    monkeypatch.setattr(settings, "llm_base_url", "", raising=False)
    monkeypatch.setattr(settings, "llm_api_key", "or-test", raising=False)

    api_key, base_url = chat_client_credentials()

    assert api_key == settings.openai_api_key
    assert base_url is None


def test_credentials_base_url_without_key_raises(monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "https://openrouter.ai/api/v1", raising=False)
    monkeypatch.setattr(settings, "llm_api_key", "", raising=False)

    with pytest.raises(RuntimeError):
        chat_client_credentials()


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


def test_construction_raises_when_base_url_set_without_key(monkeypatch):
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    monkeypatch.setattr(settings, "llm_base_url", "https://openrouter.ai/api/v1", raising=False)
    monkeypatch.setattr(settings, "llm_api_key", "", raising=False)

    with pytest.raises(RuntimeError):
        MomentAnalyzer()


def test_llm_key_alone_is_ignored_without_base_url(monkeypatch):
    # Same regression at the wired-up client level: a stray LLM_API_KEY with no LLM_BASE_URL
    # must not leak into the OpenAI client either.
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    monkeypatch.setattr(settings, "llm_base_url", "", raising=False)
    monkeypatch.setattr(settings, "llm_api_key", "or-test", raising=False)

    analyzer = MomentAnalyzer()

    # The exact resolved base_url is the SDK's own concern (it may honor an ambient
    # OPENAI_BASE_URL env var) — what matters here is that the stray OpenRouter key
    # never becomes the api_key; see test_credentials_key_without_base_url_uses_openai_key
    # for the precise base_url is None contract at the helper level.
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

        message = SimpleNamespace(content=None, refusal=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="length")])

    monkeypatch.setattr(analyzer.client.chat.completions, "create", fake_create)

    result = asyncio.run(analyzer._call_openai("hello"))

    assert result == ""


def test_call_openai_empty_choices_returns_empty_string(monkeypatch):
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    analyzer = MomentAnalyzer()

    async def fake_create(**_kwargs):
        from types import SimpleNamespace

        return SimpleNamespace(choices=[])

    monkeypatch.setattr(analyzer.client.chat.completions, "create", fake_create)

    result = asyncio.run(analyzer._call_openai("hello"))

    assert result == ""


def test_single_call_path_retries_once_on_unparseable_response(monkeypatch):
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    analyzer = MomentAnalyzer()
    responses = iter(["not json", '{"moments": []}'])
    calls = []

    async def fake_call_openai(user_prompt):
        calls.append(user_prompt)
        return next(responses)

    monkeypatch.setattr(analyzer, "_call_openai", fake_call_openai)

    segments = [TranscriptSegment(start=0, end=60, text="word " * 40, no_speech_prob=0.0)]
    raw = asyncio.run(
        analyzer._analyze_chunked(
            segments, max_moments=5, min_duration=15, max_duration=90, detected_lang="English (английском)"
        )
    )

    assert len(calls) == 2
    assert raw == '{"moments": []}'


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
    # Only 1 of 2 moments survives validation, below the max_moments=5 target, so analyze()
    # will try to top up — stub the provider call so that stays network-free and deterministic.
    monkeypatch.setattr(analyzer, "_call_provider", _no_more_moments)

    segments = [TranscriptSegment(start=0, end=100, text="word " * 40, no_speech_prob=0.0)]

    moments = asyncio.run(analyzer.analyze(segments=segments, max_moments=5, min_duration=15, max_duration=90))

    assert len(moments) == 1
    assert moments[0].title == "good"


def test_non_dict_moment_is_skipped_not_raised(monkeypatch):
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    analyzer = MomentAnalyzer()

    async def fake_analyze_chunked(*_args, **_kwargs):
        return json.dumps(
            {
                "moments": [
                    "not a dict",
                    {"start": 0, "end": 50, "title": "good", "description": "", "score": 7},
                ]
            }
        )

    monkeypatch.setattr(analyzer, "_analyze_chunked", fake_analyze_chunked)
    # Only 1 of 2 moments survives validation, below the max_moments=5 target, so analyze()
    # will try to top up — stub the provider call so that stays network-free and deterministic.
    monkeypatch.setattr(analyzer, "_call_provider", _no_more_moments)

    segments = [TranscriptSegment(start=0, end=100, text="word " * 40, no_speech_prob=0.0)]

    moments = asyncio.run(analyzer.analyze(segments=segments, max_moments=5, min_duration=15, max_duration=90))

    assert len(moments) == 1
    assert moments[0].title == "good"


def test_fractional_score_string_is_coerced(monkeypatch):
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    analyzer = MomentAnalyzer()

    async def fake_analyze_chunked(*_args, **_kwargs):
        return json.dumps({"moments": [{"start": 0, "end": 50, "title": "good", "description": "", "score": "7.5"}]})

    monkeypatch.setattr(analyzer, "_analyze_chunked", fake_analyze_chunked)
    # Only 1 moment total, below the max_moments=5 target, so analyze() will try to top up —
    # stub the provider call so that stays network-free and deterministic.
    monkeypatch.setattr(analyzer, "_call_provider", _no_more_moments)

    segments = [TranscriptSegment(start=0, end=100, text="word " * 40, no_speech_prob=0.0)]

    moments = asyncio.run(analyzer.analyze(segments=segments, max_moments=5, min_duration=15, max_duration=90))

    assert len(moments) == 1
    assert moments[0].score == 7


def test_null_score_falls_back_to_default(monkeypatch):
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    analyzer = MomentAnalyzer()

    async def fake_analyze_chunked(*_args, **_kwargs):
        return json.dumps({"moments": [{"start": 0, "end": 50, "title": "good", "description": "", "score": None}]})

    monkeypatch.setattr(analyzer, "_analyze_chunked", fake_analyze_chunked)
    # Only 1 moment total, below the max_moments=5 target, so analyze() will try to top up —
    # stub the provider call so that stays network-free and deterministic.
    monkeypatch.setattr(analyzer, "_call_provider", _no_more_moments)

    segments = [TranscriptSegment(start=0, end=100, text="word " * 40, no_speech_prob=0.0)]

    moments = asyncio.run(analyzer.analyze(segments=segments, max_moments=5, min_duration=15, max_duration=90))

    assert len(moments) == 1
    assert moments[0].score == 5
