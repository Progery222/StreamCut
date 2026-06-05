"""Server-side max_shorts volume clamp on all three request models.

0 ("Максимум") means unlimited (request_allow_unlimited_shorts defaults True), and any
value above request_max_shorts_limit is capped to the limit instead of 422'd. The flag
can be flipped off per-deploy to re-cap "Максимум" to the limit.
"""

import pytest
from config import settings
from models.schemas import CreateBatchRequest, CreateJobRequest, CreateLocalBatchRequest


def _make(model, value):
    if model is CreateJobRequest:
        return CreateJobRequest(url="https://example.com/v", max_shorts=value)
    if model is CreateBatchRequest:
        return CreateBatchRequest(urls=["https://example.com/v"], max_shorts=value)
    return CreateLocalBatchRequest(filenames=["a.mp4"], max_shorts=value)


MODELS = [CreateJobRequest, CreateBatchRequest, CreateLocalBatchRequest]


@pytest.mark.parametrize("model", MODELS)
def test_value_above_limit_is_clamped_not_rejected(model):
    req = _make(model, 999)
    assert req.max_shorts == settings.request_max_shorts_limit


@pytest.mark.parametrize("model", MODELS)
def test_value_at_limit_is_kept(model):
    req = _make(model, settings.request_max_shorts_limit)
    assert req.max_shorts == settings.request_max_shorts_limit


@pytest.mark.parametrize("model", MODELS)
def test_small_value_is_kept(model):
    req = _make(model, 3)
    assert req.max_shorts == 3


@pytest.mark.parametrize("model", MODELS)
def test_zero_means_unlimited_by_default(model):
    # 0 ("Максимум") = unlimited; request_allow_unlimited_shorts defaults True.
    req = _make(model, 0)
    assert req.max_shorts == 0


@pytest.mark.parametrize("model", MODELS)
def test_zero_clamps_to_limit_when_flag_disabled(model, monkeypatch):
    monkeypatch.setattr(settings, "request_allow_unlimited_shorts", False, raising=False)
    req = _make(model, 0)
    assert req.max_shorts == settings.request_max_shorts_limit


@pytest.mark.parametrize("model", MODELS)
def test_none_uses_default(model):
    req = _make(model, None)
    assert req.max_shorts == settings.request_default_max_shorts
