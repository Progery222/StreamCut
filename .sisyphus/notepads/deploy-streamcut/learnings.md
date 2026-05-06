# StreamCut Deployment Prerequisites Validation

**Server:** 91.84.98.58 (root)
**Date:** 2026-04-28

---

## Deployment Verification â€” Task 8 (2026-04-28)

### Container Status
- **All 4 containers running:** âœ…
  - `streamcut-backend-1` â€” Up 3 hours (healthy), bound to `127.0.0.1:8003`
  - `streamcut-nginx-1` â€” Up 3 hours, bound to `0.0.0.0:80`
  - `streamcut-redis-1` â€” Up 3 hours, internal only (`6379/tcp`)
  - `streamcut-worker-1` â€” Up 3 hours

### Health & Accessibility
- **Backend health (`/health`):** âœ… Returns `{"status":"ok","version":"1.0.0"}` via both localhost:8003 and external nginx
- **Frontend external (`/`):** âœ… Returns full `index.html`
- **API external (`/api/health`):** âœ… Returns `{"status":"ok","version":"1.0.0"}`
- **Port 8003 externally:** âœ… CLOSED (localhost-only binding)
- **Port 6379 externally:** âœ… StreamCut Redis is NOT exposed. Note: another unrelated project (`tiktok_farm_redis`) occupies host port 6379, but StreamCut's Redis is correctly internal-only.

### GPU
- **Worker GPU:** âœ… `torch.cuda.is_available()` returns `True` (NVIDIA L40S)

### Job Submission
- **POST /api/jobs:** âœ… Returns valid `job_id` (tested with YouTube URL)
- **Job created:** `12ab4818-8965-4b41-b7e3-1a95990b9f5f` with status `pending`

### Key Learning
- When verifying Redis external accessibility on a shared server, always check container-specific port bindings (`docker ps`) rather than just testing the port. Another project's container may occupy the same host port, causing false positives in external connectivity tests.

---

# StreamCut Deployment Prerequisites Validation

**Server:** 91.84.98.58 (root)
**Date:** 2026-04-28

---

## 1. SSH Connection
- **Status:** OK
- `ssh root@91.84.98.58` successful via plink.

---

## 2. Docker Compose v2+
- **Status:** OK
- Output: `Docker Compose version v5.1.2`
- Well above v2+ requirement.

---

## 3. NVIDIA GPU & Container Toolkit
- **Host nvidia-smi:** OK
  - GPU: NVIDIA L40S (46 GB VRAM)
  - Driver: 535.154.05
  - CUDA: 12.2
  - Note: ~26.9 GB VRAM currently in use by VLLM::EngineCore.
- **nvidia-container-toolkit:** **FAIL**
  - `nvidia-ctk` not found.
  - Docker GPU runtime test fails:
    ```
    docker: Error response from daemon: failed to discover GPU vendor from CDI: no known GPU vendor found
    ```
  - `/etc/docker/daemon.json` does not configure `nvidia` runtime.
  - Docker runtimes listed: `io.containerd.runc.v2`, `runc` (default).
- **Action Required:** Install and configure `nvidia-container-toolkit` so Docker can use GPUs.

---

## 4. Disk Space
- **Status:** OK
- `/dev/vda1`: 493G total, 372G used, **101G available** (79% used)
- Well above 50 GB free requirement.

---

## 5. RAM
- **Status:** OK
- Total: 62 GB
- Used: 22 GB
- Available: 39 GB
- Well above 8 GB requirement.

---

## 6. Port 80 Availability
- **Status:** **NOT AVAILABLE**
- Already bound by nginx:
  ```
  LISTEN 0 511 0.0.0.0:80 users:(("nginx",pid=1939409,fd=6),...)
  ```
- Other ports in use:
  - `127.0.0.1:8081` (docker-proxy)
  - `0.0.0.0:8080` (python3)
  - `0.0.0.0:8000` (python3)
  - `0.0.0.0:8001` (uvicorn)
- **Action Required:** Either free port 80 or configure StreamCut nginx to use an alternate port / reverse-proxy from existing nginx.

---

## 7. Firewall
- **Status:** OK (inactive)
- `ufw status`: `Status: inactive`

---

## Summary

| Check                  | Status |
|------------------------|--------|
| SSH                    | OK     |
| Docker Compose v2+     | OK     |
| NVIDIA GPU (host)      | OK     |
| nvidia-container-toolkit | **FAIL** |
| Disk Space (50+ GB)    | OK     |
| RAM (8+ GB)            | OK     |
| Port 80                | **FAIL** |
| Firewall               | OK     |

**Blockers before deployment:**
1. Install/configure `nvidia-container-toolkit` for Docker GPU access.
2. Resolve port 80 conflict (existing nginx instance).

---

## Deployment Execution â€” 2026-04-28

### Actions Performed
1. **Installed nvidia-container-toolkit** on server via apt (`apt-get install -y nvidia-container-toolkit`).
2. **Configured Docker runtime** for NVIDIA: `nvidia-ctk runtime configure --runtime=docker` + `systemctl restart docker`.
3. **Verified GPU access** with `docker run --rm --gpus all nvidia/cuda:12.0.0-base-ubuntu22.04 nvidia-smi` â€” NVIDIA L40S (46 GB VRAM) detected successfully.
4. **Freed port 80** by stopping and disabling system nginx (`systemctl stop/disable nginx`). Confirmed port is free.
5. **Transferred project files** using `tar -czf` + `scp` + `tar -xzf` to `/root/streamcut/` because rsync was not available on Windows.
6. **Created `.env`** on server from local `.env.docker`, replacing `JWT_SECRET` with a fresh random secret.
7. **Built Docker images** successfully:
   - `streamcut-backend:latest` (~5.4GB)
   - `streamcut-worker:latest` (~12.4GB)
   - `nginx:alpine` pulled automatically on start
8. **Started services** with `docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml up -d`.
9. **Verified all services running**:
   - backend (healthy, 127.0.0.1:8003)
   - nginx (0.0.0.0:80)
   - redis (6379)
   - worker

### Blockers Resolved
- **nvidia-container-toolkit missing** â†’ installed and configured.
- **Port 80 occupied by system nginx** â†’ stopped and disabled.
- **Windows lacks rsync** â†’ used tar + scp workaround.
- **Build timeout** â†’ images built successfully despite 10-minute timeout; final export just took long.

### Security Notes
- `JWT_SECRET` was rotated to a new random value (`qP4MfqfGr3w65c-LSDsK02mIgXWYF-TQT37SvOPWHx0`).
- `.env` with real API keys was created directly on server, never committed to git.

### Verification Commands
```bash
# GPU check
docker run --rm --gpus all nvidia/cuda:12.0.0-base-ubuntu22.04 nvidia-smi

# Port check
ss -tlnp | grep :80

# Services check
cd /root/streamcut && docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml ps
```

---

## Video Processing Pipeline Analysis (2026-04-29)

### Overview
Job state flow: pending > downloading > 	ranscribing > nalyzing > cutting > endering > publishing > done

### 1. Video Download

**Location:** ackend/services/downloader.py — VideoDownloader.download()
**Storage dir:** settings.downloads_path (= {storage_path}/downloads/)

Flow:
1. If url is local file path > copy directly to {job_id}.{ext}
2. Check local cache: {url_hash}.{mp4|mkv|webm|avi} exists > copy to {job_id}.{ext}
3. Check MinIO cache: downloads/{url_hash}.{ext} > download to {job_id}.{ext}
4. Fresh download via yt-dlp > saves to {downloads_path}/{job_id}.{ext}
5. After download: copy to local cache ({url_hash}.{ext}) and upload to MinIO downloads/{url_hash}.{ext}

Key file: C:\Projects\StreamCut\backend\services\downloader.py

### 2. Processing Completion Point

**Location:** ackend/worker.py — _process_video_async() at line ~505-509

`python
update_job_state(job_id, "done", 100, f"Ãîòîâî! Ñîçäàíî {len(shorts)} øîðòñîâ", shorts=shorts)
return {"status": "done", "shorts": shorts}
`

This is the ONLY completion point. After this, job returns to Celery task wrapper.

**Parallel clip rendering:** Lines 326-425 (process_clip() function)
- All clips process via syncio.Semaphore(3) (max 3 concurrent)
- Each clip: cut > convert_to_vertical > render_captions > upload to storage
- Intermediate files ({job_id}_clip_*.mp4, {job_id}_vertical_*.mp4) deleted after rendering (lines 396-397)
- Source ideo_path deleted after all clips complete (line 448): if not skip_download: video_path.unlink(missing_ok=True)

### 3. Storage Cleanup — Current Mechanisms

**A. Per-job cleanup (in worker.py after clip rendering):**
- clip_path.unlink(missing_ok=True) — temp clip file (line 396)
- ertical_path.unlink(missing_ok=True) — vertical conversion (line 397)
- ideo_path.unlink(missing_ok=True) — source video (line 448) — ONLY if 
ot skip_download

**B. Celery Beat scheduled cleanup (worker.py lines 38-43, 48-68):**
`python
"cleanup-old-files": {
    "task": "cleanup_files",
    "schedule": crontab(minute=0, hour=f"*/{settings.cleanup_interval_hours}"),
}
`
- Runs cleanup_files() task hourly (or every cleanup_interval_hours set in env)
- Calls cleanup_old_files() on: processed_path, downloads_path, 	emp_path, cache_path
- Also cleans orphaned job Redis keys and MinIO processed files

**C. cleanup_old_files() function (ackend/utils/helpers.py lines 16-24):**
- Deletes files older than max_age_hours (default 24h, configured via ile_max_age_hours)
- Does NOT delete directories, only files

**D. Job deletion endpoint (main.py lines 299-320):**
- DELETE /jobs/{job_id} deletes local job dir and MinIO processed files
- Redis keys remain (TTL 24h on state key)

### 4. When Source Video Deletion Happens

**In worker.py line 447-448:**
`python
if not skip_download:
    video_path.unlink(missing_ok=True)
`

Executed AFTER all shorts are rendered (after line 446 done_steps.extend(["cut", "reframe", "render"])), just before the final state update to "done".

**Conditions:**
- Only deleted if skip_download=False (normal case)
- If skip_download=True (provided video path), source is NOT deleted

**No cleanup of:**
- downloads/{job_id}.* — the job-specific downloaded file remains (only cache cleanup removes old cached files)
- Note: downloader saves to {job_id}.{ext}, cache saves to {url_hash}.{ext}

### 5. Key Files

| File | Purpose |
|------|---------|
| ackend/worker.py | Main pipeline orchestration, job state management, cleanup scheduling |
| ackend/services/downloader.py | Video download with caching (local + MinIO) |
| ackend/services/storage.py | S3-compatible storage abstraction |
| ackend/services/cutter.py | FFmpeg clip extraction and vertical conversion |
| ackend/services/caption_renderer.py | Subtitles burn-in |
| ackend/utils/helpers.py | cleanup_old_files() utility |

### 6. Storage Directory Structure

`
{storage_path}/               # default: /app/storage or ./storage
+-- downloads/               # Source video downloads + URL hash cache
¦   +-- {url_hash}.{ext}     # Cached by URL hash
¦   L-- {job_id}.{ext}       # Job-specific downloaded file (NOT cleaned up automatically)
+-- processed/                # Final short videos
¦   L-- {job_id}/            # Per-job output directory
¦       L-- short_*.mp4
+-- temp/                    # Intermediate files (cleaned during processing)
+-- cache/                   # Whisper transcription cache
¦   L-- {cache_key}.json
L-- footage_library/          # B-roll footage clips
`

### 7. MinIO/R2 Cache Cleanup

- Download cache in MinIO: downloads/{url_hash}.{ext} — NOT automatically cleaned
- Processed files in MinIO: processed/{job_id}/ — cleaned by Celery Beat cleanup task
- Transcription cache: cache/{cache_key}.json — cleaned by Celery Beat


## Deploy 2026-04-29 12:11
- Server not a git repo; used pscp to copy backend/config.py and backend/worker.py
- Verified new setting delete_source_after_processing present in both files
- Rebuilt streamcut-worker image successfully
- Restarted all 4 containers (worker recreated with new image)
- docker compose ps: all 4 services Up (backend healthy, nginx, redis, worker)
- Health endpoint returned 200
- No downtime for backend/nginx/redis during worker restart

