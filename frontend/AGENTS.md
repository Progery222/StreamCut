<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-05-25 | Updated: 2026-05-25 -->

# frontend

## Purpose
Vanilla HTML/CSS/JS SPA — no framework, no build step. Served by nginx in Docker, by `python -m http.server 3000` in local dev. Talks to the backend exclusively through `/api/*` (nginx rewrites this to the backend service).

## Key Files

| File | Description |
|------|-------------|
| `index.html` | Single-page shell — auth modal, navbar, job form, history/posts tabs. All UI strings in Russian. |
| `app.js` | All client logic — auth (JWT in `localStorage`), job submission, status polling, OAuth connection flows, preset save/load, posts rendering |
| `style.css` | Hand-written styles. Loaded with `?v=N` cache-buster — bump `v` when you make visible changes |
| `test-posts.html` | Standalone scratch page for prototyping the posts tab — not linked from `index.html` |

## For AI Agents

### Working In This Directory
- **No build step.** Edit files in place; nginx serves them as-is, the browser reloads. No npm, no bundler, no transpilation.
- **API base is `/api`** (see `app.js:1`). nginx rewrites `/api/(.*)` → `/$1` and proxies to backend. Don't hardcode `http://localhost:8000`.
- **Guest mode is supported.** Missing JWT → still load the app, display "Гость" as user. Don't redirect to the login modal on 401 from `/auth/me` — see the existing `catch` in `checkAuth()`.
- **Form ↔ schema parity is manual.** When you add a setting:
  1. Add the form control to `index.html`.
  2. Read it in `app.js::collectSettings()` and write it in `applySettings()`.
  3. Include it in the preset save/load path.
  4. Update `backend/models/schemas.py::CreateJobRequest` + `CreateBatchRequest`.
  5. Read it in `backend/worker.py::_process_video_async()`.
- **All user-facing strings are Russian.** Logs/console messages can stay English; visible text stays Russian for parity.
- **Bump the `?v=` query** on `style.css` (and add one to `app.js` if needed) when shipping a visible change — nginx caches aggressively in prod.

### Testing Requirements
- No JS unit tests. End-to-end QA is done with the Playwright MCP (see screenshots `qa_*.png` at the repo root) or by hand. If a change is visual, attach a fresh screenshot.

### Common Patterns
- Direct DOM with `document.getElementById` — no jQuery, no virtual DOM.
- `let`-scoped module-level state at the top of `app.js` (`currentJobId`, `pollingInterval`, etc.). Treat these as the app's state container.
- `authHeaders()` helper attaches the `Authorization: Bearer <token>` header conditionally — every protected fetch should use it.
- Polling intervals (`pollingInterval`, `batchPollingInterval`) — always `clearInterval()` before reassigning to avoid leaks.

## Dependencies

### Internal
- Talks to every endpoint defined in `../backend/main.py` and `../backend/routers/*.py`. The OpenAPI snapshot at `../openapi.json` is the contract reference.

### External
- Google Fonts (DM Sans) loaded via `<link>` in `index.html`.
- nginx (in prod) for serving + `/api` proxying — see `../nginx.conf`.

<!-- MANUAL: Add hand-written notes below this line; they survive regeneration. -->
