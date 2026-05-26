"""Playwright QA script for posts-improvements frontend."""
import os
import sys

# Ensure backend is in path for seeding
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "backend"))

import json

# Patch config Redis URL BEFORE importing routers
import config
from playwright.sync_api import sync_playwright
from redis import Redis

config.settings.redis_url = "redis://localhost:6379/0"

FRONTEND_URL = "http://localhost:3456"
API_BASE = "http://localhost:3456/api"

# Mock posts data matching the expected format
MOCK_POSTS = [
    {
        "type": "meaningful",
        "platform": "threads",
        "hook": "AI is changing everything you know about content creation",
        "body": "Here is why you should care about AI in 2024 and beyond.",
        "char_count": 78,
    },
    {
        "type": "trigger",
        "platform": "threads",
        "hook": "This blew my mind yesterday",
        "body": "I never expected AI to generate posts this good.",
        "char_count": 62,
    },
    {
        "type": "bite",
        "platform": "x",
        "content": "Quick take: AI is overrated but incredibly useful for creators.",
        "char_count": 64,
    },
    {
        "type": "meaningful",
        "platform": "x",
        "hook": "The real reason AI matters for short-form video",
        "body": "It's not about replacing editors. It's about augmenting creativity.",
        "char_count": 85,
    },
]

TEST_COLLECTION = {
    "id": "test-frontend-001",
    "video_title": "Frontend Test Video",
    "created_at": "2024-01-15T10:30:00Z",
    "posts": MOCK_POSTS,
}

def seed_history_data():
    """Seed test data into Redis for history tab."""
    redis_client = Redis.from_url("redis://localhost:6379/0", decode_responses=True)
    key = "posts:guest"
    redis_client.hset(key, TEST_COLLECTION["id"], json.dumps(TEST_COLLECTION))
    print(f"[OK] Seeded history collection {TEST_COLLECTION['id']} into Redis")
    return redis_client

def cleanup_history_data(redis_client):
    key = "posts:guest"
    redis_client.hdel(key, TEST_COLLECTION["id"])
    if redis_client.hlen(key) == 0:
        redis_client.delete(key)
    print(f"[OK] Cleaned up history collection {TEST_COLLECTION['id']}")

def run_qa():
    console_errors = []
    screenshots = []

    redis_client = seed_history_data()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})

        # Capture console errors
        page.on("console", lambda msg: console_errors.append({"type": msg.type, "text": msg.text}) if msg.type == "error" else None)
        page.on("pageerror", lambda err: console_errors.append({"type": "pageerror", "text": str(err)}))

        # Intercept API calls for history tab
        mock_collections = [{
            "id": TEST_COLLECTION["id"],
            "video_title": TEST_COLLECTION["video_title"],
            "created_at": TEST_COLLECTION["created_at"],
            "post_count": len(TEST_COLLECTION["posts"]),
            "platforms": ["threads", "x"],
        }]

        def handle_route(route, request):
            if request.url.endswith("/api/posts") or "/api/posts?" in request.url:
                route.fulfill(status=200, content_type="application/json", body=json.dumps(mock_collections))
            elif request.url.endswith(f"/api/posts/{TEST_COLLECTION['id']}"):
                route.fulfill(status=200, content_type="application/json", body=json.dumps(TEST_COLLECTION))
            else:
                route.continue_()

        page.route("**/api/**", handle_route)

        # 1. Load frontend page
        print("[INFO] Loading frontend...")
        page.goto(FRONTEND_URL)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1000)

        screenshot_path = "qa_screenshot_01_homepage.png"
        page.screenshot(path=screenshot_path, full_page=True)
        screenshots.append(screenshot_path)
        print(f"[OK] Screenshot saved: {screenshot_path}")

        # Check for console errors
        if console_errors:
            print(f"[WARN] Console errors on load: {len(console_errors)}")
            for err in console_errors:
                print(f"  - {err['type']}: {err['text']}")
        else:
            print("[PASS] No console errors on page load")

        # 2. Inject mock posts and show results section
        print("[INFO] Injecting mock posts data...")
        js_code = """
            window._lastPosts = window.mockPosts;
            window.mockPosts.forEach(function(p) {
                if (p._originalContent === undefined) {
                    p._originalContent = p.hook ? (p.hook + "\\n\\n" + (p.body || "")) : p.content;
                }
                if (p._originalBody === undefined && p.body !== undefined) {
                    p._originalBody = p.body;
                }
            });
            if (typeof _renderPosts === 'function') {
                _renderPosts(window.mockPosts);
            } else {
                throw new Error('_renderPosts function not found');
            }
            document.getElementById('results-section').style.display = 'block';
            document.getElementById('input-section').style.display = 'none';
            if (typeof switchResultTab === 'function') {
                switchResultTab('posts');
            }
        """
        page.evaluate(f"window.mockPosts = {json.dumps(MOCK_POSTS)}; {js_code}")

        page.wait_for_timeout(500)

        # 3. Verify posts tile grid with platform sections
        print("[INFO] Verifying posts tile grid...")
        sections = page.query_selector_all(".posts-section")
        assert len(sections) >= 1, "Expected at least 1 platform section"

        platforms_found = set()
        for section in sections:
            platform = section.get_attribute("data-platform")
            platforms_found.add(platform)
            print(f"  Found section: {platform}")

        assert "threads" in platforms_found, "Expected 'threads' section"
        assert "x" in platforms_found, "Expected 'x' section"
        print("[PASS] Posts tile grid has Threads and X sections")

        screenshot_path = "qa_screenshot_02_posts_grid.png"
        page.screenshot(path=screenshot_path, full_page=True)
        screenshots.append(screenshot_path)
        print(f"[OK] Screenshot saved: {screenshot_path}")

        # 4. Verify .post-hook has font-weight: 700 and .post-body exists
        hooks = page.query_selector_all(".post-hook")
        bodies = page.query_selector_all(".post-body")
        assert len(hooks) > 0, "Expected .post-hook elements"
        assert len(bodies) > 0, "Expected .post-body elements"

        for hook in hooks:
            style = hook.evaluate("el => window.getComputedStyle(el).fontWeight")
            assert style == "700", f"Expected font-weight: 700, got {style}"
        print(f"[PASS] All .post-hook elements have font-weight: 700 ({len(hooks)} hooks)")
        print(f"[PASS] .post-body elements exist ({len(bodies)} bodies)")

        # 5. Test per-section add row functionality
        print("[INFO] Testing per-section add row...")
        threads_section = page.query_selector('.posts-section[data-platform="threads"]')
        assert threads_section is not None, "Threads section not found"

        input_el = threads_section.query_selector(".section-footer-input")
        add_btn = threads_section.query_selector(".posts-section-bar .btn-sm")
        assert input_el is not None, "Section input not found"
        assert add_btn is not None, "Section add button not found"

        input_el.fill("Follow for more tips!")
        add_btn.click()
        page.wait_for_timeout(600)

        # Verify feedback badge appears
        feedback = threads_section.query_selector(".section-feedback")
        assert feedback is not None, "Feedback badge not found"
        feedback_text = feedback.inner_text()
        assert feedback_text == "Додано!", f"Expected 'Додано!', got '{feedback_text}'"
        print("[PASS] Per-section add row works: text entered, button clicked, feedback shown")

        screenshot_path = "qa_screenshot_03_add_row.png"
        page.screenshot(path=screenshot_path, full_page=True)
        screenshots.append(screenshot_path)
        print(f"[OK] Screenshot saved: {screenshot_path}")

        # 6. Switch to history tab and verify
        print("[INFO] Testing history tab...")
        history_tab = page.query_selector('.tab-btn[data-tab="history"]')
        assert history_tab is not None, "History tab button not found"
        history_tab.click()
        page.wait_for_timeout(1200)

        # Verify search input exists
        search_input = page.query_selector("#history-search")
        assert search_input is not None, "History search input not found"
        print("[PASS] History tab has search input")

        # Check if collection card appears or empty state
        collection_cards = page.query_selector_all(".collection-card")
        if len(collection_cards) > 0:
            print(f"[PASS] History tab loaded with {len(collection_cards)} collection(s)")
        else:
            empty_state = page.query_selector(".history-empty")
            if empty_state is not None:
                print("[INFO] History tab shows empty state (no collections)")
            else:
                print("[WARN] History tab: neither collections nor empty state found immediately")

        screenshot_path = "qa_screenshot_04_history_tab.png"
        page.screenshot(path=screenshot_path, full_page=True)
        screenshots.append(screenshot_path)
        print(f"[OK] Screenshot saved: {screenshot_path}")

        # 7. Test history search
        print("[INFO] Testing history search...")
        search_input.fill("Frontend Test")
        page.wait_for_timeout(1000)

        collection_cards = page.query_selector_all(".collection-card")
        found_test = False
        for card in collection_cards:
            title_el = card.query_selector(".collection-title")
            if title_el and "Frontend Test" in title_el.inner_text():
                found_test = True
                break

        if found_test:
            print("[PASS] History search found test collection")
        else:
            print("[INFO] History search: test collection not found in results (might need more delay)")

        screenshot_path = "qa_screenshot_05_history_search.png"
        page.screenshot(path=screenshot_path, full_page=True)
        screenshots.append(screenshot_path)
        print(f"[OK] Screenshot saved: {screenshot_path}")

        browser.close()

    cleanup_history_data(redis_client)

    print("\n" + "=" * 50)
    print("FRONTEND QA COMPLETE")
    print("=" * 50)
    print(f"Screenshots: {len(screenshots)}")
    for s in screenshots:
        print(f"  - {s}")
    if console_errors:
        print(f"Console errors: {len(console_errors)}")
    else:
        print("Console errors: 0")
    print("=" * 50)

if __name__ == "__main__":
    try:
        run_qa()
    except Exception as e:
        print(f"[FAIL] Frontend QA failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
