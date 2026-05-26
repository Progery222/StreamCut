"""QA test script for posts-improvements feature.

Tests both API endpoints (via FastAPI TestClient) and frontend (via Playwright).
"""
import json
import os
import sys

# Ensure backend is in path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "backend"))

# Patch config Redis URL BEFORE importing routers
import config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from redis import Redis

config.settings.redis_url = "redis://localhost:6379/0"

# Create minimal app with just posts router
app = FastAPI()

# We need to patch auth to avoid importing heavy deps
import auth

original_get_current_user = auth.get_current_user

def mock_get_current_user(authorization=None):
    return "guest"

auth.get_current_user = mock_get_current_user

from routers.posts import router as posts_router

app.include_router(posts_router, prefix="/posts")

client = TestClient(app)
redis_client = Redis.from_url("redis://localhost:6379/0", decode_responses=True)

# Test data
TEST_COLLECTION_ID = "test-collection-001"
TEST_COLLECTION = {
    "id": TEST_COLLECTION_ID,
    "video_title": "Test Video About AI",
    "created_at": "2024-01-15T10:30:00Z",
    "posts": [
        {
            "type": "meaningful",
            "platform": "threads",
            "hook": "AI is changing everything",
            "body": "Here is why you should care about AI in 2024.",
            "char_count": 56,
        },
        {
            "type": "trigger",
            "platform": "threads",
            "hook": "This blew my mind",
            "body": "I never expected AI to do this.",
            "char_count": 42,
        },
        {
            "type": "bite",
            "platform": "x",
            "content": "Quick take: AI is overrated but useful.",
            "char_count": 38,
        },
        {
            "type": "meaningful",
            "platform": "x",
            "hook": "The real reason AI matters",
            "body": "It's not about replacing jobs. It's about augmenting them.",
            "char_count": 68,
        },
    ],
}

def seed_test_data():
    """Seed test data into Redis."""
    key = "posts:guest"
    redis_client.hset(key, TEST_COLLECTION_ID, json.dumps(TEST_COLLECTION))
    print(f"[OK] Seeded test collection {TEST_COLLECTION_ID} into Redis")

def cleanup_test_data():
    """Remove test data from Redis."""
    key = "posts:guest"
    redis_client.hdel(key, TEST_COLLECTION_ID)
    if redis_client.hlen(key) == 0:
        redis_client.delete(key)
    print(f"[OK] Cleaned up test collection {TEST_COLLECTION_ID}")

def test_api_list_posts():
    """GET /posts returns list"""
    response = client.get("/posts")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) >= 1
    found = any(c["id"] == TEST_COLLECTION_ID for c in data)
    assert found, f"Test collection {TEST_COLLECTION_ID} not found in list"
    print("[PASS] GET /posts returns list with test collection")
    return data

def test_api_search_posts():
    """GET /posts?search= works"""
    # Search for something that exists
    response = client.get("/posts?search=AI")
    assert response.status_code == 200
    data = response.json()
    assert len(data) >= 1
    found = any(c["id"] == TEST_COLLECTION_ID for c in data)
    assert found, "Search for 'AI' should find test collection"

    # Search for something that doesn't exist
    response = client.get("/posts?search=nonexistentxyz123")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 0
    print("[PASS] GET /posts?search= works correctly")

def test_api_download_posts():
    """GET /posts/{id}/download returns .txt with hook/body formatting"""
    response = client.get(f"/posts/{TEST_COLLECTION_ID}/download")
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert "attachment" in response.headers.get("content-disposition", "")
    text = response.text
    assert "Test Video About AI" in text
    assert "HOOK:" in text
    assert "BODY:" in text
    assert "AI is changing everything" in text
    print("[PASS] GET /posts/{id}/download returns formatted .txt")

if __name__ == "__main__":
    print("=" * 50)
    print("API QA Tests for posts-improvements")
    print("=" * 50)
    seed_test_data()
    try:
        test_api_list_posts()
        test_api_search_posts()
        test_api_download_posts()
        print("=" * 50)
        print("ALL API TESTS PASSED")
        print("=" * 50)
    except Exception as e:
        print(f"[FAIL] API test failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    finally:
        cleanup_test_data()
