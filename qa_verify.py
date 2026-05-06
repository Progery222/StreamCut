from playwright.sync_api import sync_playwright
import os

FRONTEND_DIR = r"C:\Projects\StreamCut\frontend"
INDEX_HTML = os.path.join(FRONTEND_DIR, "index.html")

def run_verification():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        
        # Load page via file://
        page.goto(f"file:///{INDEX_HTML.replace('\\', '/')}")
        page.wait_for_load_state("networkidle")
        
        # === Bug 1: Verify no duplicate ID ===
        history_list_count = page.locator('#history-list').count()
        tab_history_list_count = page.locator('#tab-history-list').count()
        
        print(f"[BUG 1] #history-list count: {history_list_count}")
        print(f"[BUG 1] #tab-history-list count: {tab_history_list_count}")
        
        bug1_pass = history_list_count == 1 and tab_history_list_count == 1
        print(f"[BUG 1] PASS: {bug1_pass}")
        
        # Mock API responses
        page.route("**/api/**", lambda route: route.fulfill(status=200, body='[]', headers={"Content-Type": "application/json"}))
        
        # Trigger auth as guest
        page.evaluate("""
            localStorage.removeItem('token');
            checkAuth();
        """)
        page.wait_for_timeout(500)
        
        # === Simulate posts with hook+body to test Bug 2 ===
        page.evaluate("""
            // Mock posts data with hook+body (where body could be null)
            window._lastPosts = [
                {
                    platform: "twitter",
                    type: "meaningful",
                    hook: "This is a hook",
                    body: null,
                    char_count: 20
                },
                {
                    platform: "twitter",
                    type: "trigger",
                    hook: "Another hook",
                    body: "Original body text",
                    char_count: 40
                }
            ];
            
            // Initialize _originalBody as the code does
            window._lastPosts.forEach(p => {
                if (p._originalContent === undefined) {
                    p._originalContent = p.hook ? (p.hook + "\\n\\n" + (p.body || "")) : p.content;
                }
                if (p._originalBody === undefined && p.body !== undefined) {
                    p._originalBody = p.body;
                }
            });
            
            // Show results to render posts
            currentOutputMode = "posts";
            showResults({
                shorts: [],
                posts: window._lastPosts,
                output_mode: "posts"
            });
        """)
        page.wait_for_timeout(500)
        
        # Take screenshot of posts tab
        page.screenshot(path=r"C:\Projects\StreamCut\qa_posts_tab.png", full_page=True)
        print("[SCREENSHOT] Saved qa_posts_tab.png")
        
        # === Bug 2: Test applySectionText with null body ===
        # Click add row button on twitter section
        add_btn = page.locator('.posts-section[data-platform="twitter"] .section-footer-input')
        if add_btn.count() > 0:
            add_btn.fill("Additional footer text")
            page.locator('.posts-section[data-platform="twitter"] button.btn-sm').first.click()
            page.wait_for_timeout(500)
            
            # Check that no "null" appears in the DOM
            page_content = page.content()
            has_null_text = '>null<' in page_content or 'null\n\n' in page_content or 'null' in page.locator('.post-body').first.inner_text()
            
            body_text = page.locator('.post-body').first.inner_text()
            print(f"[BUG 2] First post body after add: '{body_text}'")
            
            bug2_pass = "null" not in body_text.lower()
            print(f"[BUG 2] PASS: {bug2_pass}")
        else:
            print("[BUG 2] Could not find section input, skipping interactive test")
            bug2_pass = False
        
        # Take final screenshot
        page.screenshot(path=r"C:\Projects\StreamCut\qa_final.png", full_page=True)
        print("[SCREENSHOT] Saved qa_final.png")
        
        browser.close()
        
        print("\n" + "="*50)
        print("FINAL VERDICT:")
        print(f"  Bug 1 (Duplicate ID): {'PASS' if bug1_pass else 'FAIL'}")
        print(f"  Bug 2 (Null concat):  {'PASS' if bug2_pass else 'FAIL'}")
        if bug1_pass and bug2_pass:
            print("  OVERALL: PASS")
        else:
            print("  OVERALL: FAIL")
        print("="*50)

if __name__ == "__main__":
    run_verification()
