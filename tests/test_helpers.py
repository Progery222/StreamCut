from urllib.parse import unquote

import pytest
from utils.helpers import content_disposition, safe_filename, url_to_id


def test_safe_filename_strips_special_chars():
    assert safe_filename("Hello, World!") == "Hello-World"


@pytest.mark.parametrize(
    ("name", "expected_ascii"),
    [
        ("short_1.mp4", "short_1.mp4"),  # pure ASCII — unchanged stem
        ("short_1_сравнение.mp4", "short_1_.mp4"),  # partial ASCII stem survives
        ("сравнение.mp4", "short.mp4"),  # all-Cyrillic stem -> real stem, NOT bare ".mp4"
        ("видео.mp4", "short.mp4"),
    ],
)
def test_content_disposition_ascii_fallback_and_rfc5987(name, expected_ascii):
    cd = content_disposition(name)
    # The bug was a latin-1 UnicodeEncodeError on this header — it must encode cleanly.
    cd.encode("latin-1")
    assert cd.startswith(f'attachment; filename="{expected_ascii}"')
    enc = cd.split("filename*=UTF-8''", 1)[1]
    assert unquote(enc) == name


def test_content_disposition_no_bare_extension():
    """Lock the stem-guard: an all-non-ASCII name never yields a bare-extension filename."""
    cd = content_disposition("документ.pdf")
    assert 'filename=".pdf"' not in cd
    assert 'filename="short.pdf"' in cd


def test_safe_filename_truncates_to_max_length():
    result = safe_filename("a" * 100, max_length=10)
    assert len(result) == 10


def test_safe_filename_fallback_for_empty():
    assert safe_filename("!!!") == "video"


def test_safe_filename_keeps_unicode():
    assert "Привет" in safe_filename("Привет мир")


def test_url_to_id_is_deterministic():
    url = "https://youtube.com/watch?v=abc123"
    assert url_to_id(url) == url_to_id(url)


def test_url_to_id_length():
    assert len(url_to_id("https://example.com")) == 12
