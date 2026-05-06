# Manual QA Report — Post-Quality Implementation
**Server:** http://91.84.98.58  
**Date:** 2026-04-30  
**Tester:** Sisyphus-Junior  

---

## Scenario 1: Health Check
**Expected:** GET /api/health returns healthy status  
**Actual:**
- GET /api/health → 301 Redirect to HTTPS
- GET https://91.84.98.58/api/health → 404 Not Found
- GET https://91.84.98.58/health → 200 OK, body: `{"ok":true,"nodes":0,"streams":40}`

**Verdict:** Health endpoint exists but at `/health` (not `/api/health`). Server responds. **PARTIAL PASS**

---

## Scenario 2: Create Job with output_mode="posts" + post_footer
**Expected:** POST /api/jobs accepts output_mode and post_footer, creates job  
**Actual:**
- Inspected OpenAPI schema at `/openapi.json`
- Server title: **"Stream Relay"** (not StreamCUT)
- Available endpoints: `/api/nodes/heartbeat`, `/api/devices`, `/api/nodes`, `/health`, `/download/{filename}`, `/api/jobs`, `/api/jobs/{job_id}`, `/api/batch`, `/api/batch/{batch_id}`, `/api/phones`, `/api/accounts`, etc.
- No endpoint accepts `output_mode` or `post_footer` parameters
- No `posts` array in any response schema
- `/api/jobs` returns video publishing jobs for a phone farm (tiktok upload jobs, not AI video analysis)

**Attempted payload:**
```json
{
  "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
  "output_mode": "posts",
  "post_footer": "Follow for more!"
}
```
**Response:** 422 Validation Error (unknown fields)

**Verdict:** Expected API does not exist on this server. **FAIL**

---

## Scenario 3: Verify Posts Generated
**Expected:** Job result contains `posts` array with `PostItem` objects, each having `content` field  
**Actual:** Job objects contain fields like `job_id`, `kind`, `platform`, `content_key`, `caption`, `status`, `phone_id`, `batch_id`. No `posts` array. No `content` field for posts.

**Verdict:** No post generation capability found. **FAIL**

---

## Scenario 4: Footer Appears in Post Content
**Expected:** When `post_footer` provided, posts include footer text  
**Actual:** N/A — no post generation capability.

**Verdict:** Cannot test. **FAIL**

---

## Scenario 5: Batch Mode with post_footer
**Expected:** POST /api/batch accepts batch of URLs with post_footer  
**Actual:**
- POST /api/batch → 404 Not Found (no such endpoint)
- GET /api/batch/{batch_id} exists but returns phone farm batch status, not video processing batch

**Verdict:** Batch endpoint for video processing does not exist. **FAIL**

---

## Server Identity Mismatch
The server at 91.84.98.58 is running **Stream Relay** (phone farm / social media publishing automation), not **StreamCUT** (AI video-to-shorts converter). 

**Evidence:**
- Swagger UI title: "Stream Relay - Swagger UI"
- Jobs are `kind: "publish_video"` for TikTok phone farm
- Endpoints relate to nodes, devices, phones, accounts, video publishing
- No transcription, analysis, cutting, reframing, or post generation endpoints

---

## Final Verdict
**Scenarios 1/5 pass** | **VERDICT: FAIL**

The server health check responds, but the expected post-quality API (output_mode="posts", post_footer, post generation) is **not present** on the target server. The deployed application is a different system entirely (Stream Relay phone farm, not StreamCUT AI video processor).

**Recommendation:** Verify the correct server IP/port for the StreamCUT application before re-running QA.
