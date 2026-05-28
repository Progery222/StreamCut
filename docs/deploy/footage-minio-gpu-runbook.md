# Runbook: Upload Footage to MinIO + Enable GPU Worker

**Target**: production server `atom@10.20.87.230` (RTX 5080, Ubuntu 24.04)
**Prerequisites**: PRs US-001 / US-002 / US-003 merged into `main`
**Estimated downtime for streamcut stack**: ~30-60 seconds during step 7

---

## Security gate (before anything else)

Credentials `by01admin / 8TyohhWwt8MjXFVb` from the previous `git stash@{0}` appeared in chat logs.
**They must be revoked before this runbook is executed.** This runbook assumes new scoped credentials
will be issued for the `streamcut` bucket only — never reuse the leaked pair.

---

## Step 1 — Audit credential collision with other stacks

SSH to the server:

```bash
ssh -i ~/.ssh/id_ed25519_video atom@10.20.87.230
```

Check if other stacks already use MinIO with the same access key:

```bash
grep -h MINIO_ACCESS_KEY \
  ~/repos/streamcut/.env \
  ~/repos/atome-studio/.env \
  ~/repos/agentMUSIC/.env \
  ~/repos/SportZavod/.env \
  ~/video-transcribe/.env \
  2>/dev/null | sort -u
```

- If empty → safe to proceed with brand-new scoped credentials.
- If shared → **DO NOT rotate** the shared one. Create a separate scoped key for streamcut and leave the existing one alone.

## Step 2 — Create new scoped MinIO credentials

In the MinIO admin console (https://10.25.172.208:9001 or similar):

1. **Identity → Service Accounts → Create Account**
2. Policy (paste as inline policy on the account):
   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Effect": "Allow",
         "Action": [
           "s3:GetObject", "s3:PutObject", "s3:DeleteObject",
           "s3:ListBucket", "s3:GetBucketLocation",
           "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"
         ],
         "Resource": ["arn:aws:s3:::streamcut", "arn:aws:s3:::streamcut/*"]
       }
     ]
   }
   ```
3. Save the **Access Key** and **Secret Key**. These go into `.env` only — never into `docker-compose.yml`.

## Step 3 — Verify bucket and lifecycle rule

```bash
# Use mc CLI from anywhere with access to MinIO:
mc alias set sc https://10.25.172.208:9000 <NEW_ACCESS_KEY> <NEW_SECRET_KEY> --insecure
mc ls sc/ | grep streamcut || mc mb sc/streamcut --insecure
mc ilm rule add sc/streamcut --abort-incomplete-multipart-days 1 --insecure
mc ilm ls sc/streamcut --insecure
```

The lifecycle rule ensures that orphan multipart uploads (likely after VPN drops during the upload step)
get cleaned up automatically and do not count against bucket quota.

## Step 4 — Append to server `.env`

On the server:

```bash
cd ~/repos/streamcut
cat >> .env <<'EOF'

# MinIO (footage + future processed artifacts)
MINIO_URL=https://10.25.172.208:9000
MINIO_PUBLIC_URL=https://10.25.172.208:9000
MINIO_BUCKET=streamcut
MINIO_TLS_VERIFY=false
MINIO_ACCESS_KEY=__REPLACE_WITH_NEW_SCOPED_KEY__
MINIO_SECRET_KEY=__REPLACE_WITH_NEW_SCOPED_SECRET__
# Start with 1 to avoid VRAM OOM on RTX 5080; raise after first stable runs.
CELERY_CONCURRENCY=1
EOF
nano .env  # paste real key/secret in place of placeholders, save
```

`MINIO_TLS_VERIFY=false` is acceptable here because the MinIO endpoint is on the internal LAN with a
self-signed certificate. For external MinIO use `MINIO_CA_BUNDLE=/path/to/ca.pem` instead.

## Step 5 — Transfer footage to a staging directory

From your local laptop (in another shell), **before** any docker work on the server:

```powershell
# PowerShell
scp -i $env:USERPROFILE\.ssh\id_ed25519_video -r .\storage\footage_library\ atom@10.20.87.230:~/footage_stage/
```

This is the slow step: 7.3GB over VPN ≈ 2-4 hours. It runs independently of the server stack — streamcut
keeps running in CPU mode during the transfer.

## Step 6 — Upload footage to MinIO (from the server, over LAN)

After `scp` finishes, on the server:

```bash
cd ~/repos/streamcut
# Make sure server pulled the merged main first:
git pull --ff-only origin main

# Use the freshly built backend image's python environment (it has boto3):
docker compose run --rm \
  -v ~/footage_stage:/footage_stage \
  backend \
  python -m scripts.upload_footage_to_minio --source-dir /footage_stage
```

Expected output (idempotent — re-run safe if VPN drops):

```
INFO Uploading manifest library.json (overwrite)
INFO Found 712 chunk file(s) under /footage_stage
INFO progress: 50/712 (uploaded=50 skipped=0 failed=0)
...
INFO DONE: uploaded=712 skipped=0 failed=0
```

**Acceptance**: `failed=0`. If any failures, re-run the same command — `storage.exists()` will skip the
already-uploaded files (HEAD check).

## Step 7 — Drain in-flight Celery jobs

Check if anything is processing right now:

```bash
cd ~/repos/streamcut
docker compose exec worker celery -A worker inspect active 2>&1 | grep -E "uuid|empty"
```

- `- empty -` → safe to redeploy.
- Output shows tasks → wait or `docker compose exec worker celery -A worker control shutdown` (graceful).

## Step 8 — Sanity check merged compose spec

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml config | grep -A 10 "worker:" | head -40
```

Confirm the `worker` service section:

- Has `dockerfile: Dockerfile.gpu`
- Has `deploy.resources.reservations.devices` with `driver: nvidia`
- **Does NOT have** `./backend:/app` in volumes (US-002 ensures `!override` strips it)

## Step 9 — Deploy GPU stack

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

Expect 30-60 seconds while images rebuild and worker + backend recreate. Other stacks
(`video-transcribe`, `dashboard`) are unaffected.

## Step 10 — Four GPU smoke checks (BEFORE end-to-end)

All four must succeed:

```bash
# 10a) GPU visible at container hardware level
docker compose exec worker nvidia-smi | head -10
# → must show RTX 5080 table

# 10b) PyTorch sees CUDA
docker compose exec worker python -c "import torch; print('CUDA:', torch.cuda.is_available())"
# → "CUDA: True"

# 10c) YOLO model is baked into image (no network re-download)
docker compose exec --workdir /app worker python -c "from ultralytics import YOLO; YOLO('yolov8n.pt'); print('YOLO OK')"
# → "YOLO OK"

# 10d) Worker can talk to MinIO and sees footage_library/ in the bucket
docker compose exec worker python -c "from services.storage import storage; print('footage keys:', len(storage.list_keys('footage_library/')))"
# → "footage keys: 713" (1 manifest + 712 chunks, or whatever the upload report said)
```

**If any of 10a-10d fails**, STOP and roll back (see Rollback below) — do not proceed to E2E.

## Step 11 — End-to-end test job

Open SSH tunnel from your laptop:

```powershell
ssh -i $env:USERPROFILE\.ssh\id_ed25519_video -L 8092:localhost:8092 atom@10.20.87.230
```

In the browser → http://localhost:8092

1. Switch to **«Локальная папка»** tab
2. Navigate: `downloads` → `2023` → pick a **short** test file (avoid the 2.3GB ones for first run)
3. Settings:
   - `footage_layout=footage_bottom`
   - `footage_category=gta`
   - `max_shorts=2`
4. Press «Обработать папку»
5. Watch progress in UI. In another terminal on the server:
   ```bash
   docker compose logs -f worker | grep -E "Footage chunk fetched|error|RENDER|done"
   ```
6. After completion:
   - Status must be `done`
   - Output MP4 lives under `~/streamcut-output/<safe_filename>/short_*.mp4`
   - `ffprobe ~/streamcut-output/<safe_filename>/short_1.mp4 2>&1 | grep "Stream\|Duration"` → 9:16 aspect (1080×1920 or similar), duration >= 15s
   - Worker logs contain at least one `Footage chunk fetched from MinIO: footage_library/gta/...`

## Step 12 — Cleanup

After 24h of stable operation:

```bash
# Drop the stash holding old AI-agent edits (no longer needed)
cd ~/repos/streamcut
git stash drop stash@{0} 2>/dev/null || true

# Optional: remove staging directory (footage stays in MinIO + warm cache on first job)
rm -rf ~/footage_stage
```

---

## Rollback

If any step fails after redeploy, return to CPU mode without losing data:

```bash
cd ~/repos/streamcut

# Option 1: bypass bucket check temporarily if MinIO went down
echo "MINIO_SKIP_BUCKET_CHECK=true" >> .env
docker compose restart backend worker

# Option 2: full revert to CPU stack (no GPU overlay)
docker compose -f docker-compose.yml up -d --build

# Option 3: rollback the merge commit
git revert <merge-commit> && git push origin main
# Then on server: git pull && docker compose up -d --build
```

`storage/footage_library/` on the server (if you kept warm cache) keeps the worker functional even with
MinIO unreachable, because `_ensure_local()` returns the local file path first.

---

## Acceptance summary

- [ ] Step 2: New scoped MinIO creds issued, leaked creds revoked
- [ ] Step 3: bucket `streamcut` exists with lifecycle rule
- [ ] Step 4: `.env` on server contains new creds + `CELERY_CONCURRENCY=1`
- [ ] Step 6: upload script reports `failed=0`
- [ ] Step 10: 4/4 smoke checks pass
- [ ] Step 11: E2E job completes with B-roll from MinIO chunks visible in worker logs
- [ ] Step 12: stash dropped, optionally stage dir removed

---

## Enable NVENC GPU encoder (optional, after baseline GPU pipeline is stable)

By default ffmpeg renders shorts via `libx264` (CPU). On an RTX-class GPU, switching to `h264_nvenc`
makes the render stage **5-10× faster** at comparable quality. The fallback to CPU is preserved —
no code change needed to roll back, just toggle one env var.

```bash
cd ~/repos/streamcut
cat >> .env <<'EOF'

# FFmpeg GPU encoder (opt-in)
USE_GPU_ENCODER=true
GPU_ENCODER_PRESET=p4
GPU_ENCODER_CQ=23
EOF
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d worker
```

**Tuning:**
- `GPU_ENCODER_PRESET=p1..p7`: lower = faster, higher = better quality at same bitrate. `p4` is a good middle ground.
- `GPU_ENCODER_CQ=0..51`: lower = better quality, higher = smaller files. `23` matches the default `libx264 -crf 23`.

**Verify the switch:**
```bash
# Re-submit the same E2E job and time the render stage:
docker compose logs --since 5m worker | grep -E "Render:|Готово"
# Time delta from "Render: style=..." to "Готово" should be 5-10× shorter than CPU baseline.
```

**Rollback to CPU:** remove the three lines from `.env` and `docker compose ... up -d worker`. No code change.

---

## Скачивание шортсов

Worker сохраняет шортсы в MinIO `atome-videos/processed/<safe_filename>/short_N_<slug>.mp4`. Backend
проксирует их через endpoint `GET /files/{key:path}` — UI и любой клиент через SSH-туннель
скачивают через `http://localhost:8092/files/processed/<safe_filename>/short_N.mp4`.

Прямой MinIO URL (`https://10.25.172.208:9000/...`) НЕ возвращается фронту, потому что внутренний
LAN IP сервера недоступен из браузера через SSH-туннель. Эндпоинт `/files/{key}` whitelist'ит
только префикс `processed/` — попытка выкачать `footage_library/`, `cache/`, `downloads/` через
этот же endpoint вернёт 400.

### Retention

В коде есть два независимых env-ключа:

| Ключ | Default | Что регулирует |
|---|---|---|
| `FILE_MAX_AGE_HOURS` | 24 | mtime-based cleanup **локальных** файлов в `storage/processed/`, `storage/downloads/`, `storage/temp/`, `storage/cache/` |
| `JOB_STATE_TTL_SECONDS` | 86400 (24h) | TTL Redis-ключа `job:*:state` (история job в UI) |

**Важно про MinIO**: текущая `cleanup_files` ([worker.py:53-86](../../backend/worker.py#L53-L86)) удаляет
MinIO-префикс `processed/<folder>/` **только** если Redis-ключ ещё жив и при этом локальная
папка не существует. После истечения `JOB_STATE_TTL_SECONDS` Redis-ключ исчезает — cleanup до
такого job-а больше не дойдёт, и **MinIO-объекты остаются в bucket навсегда**. Это известное
ограничение; долгосрочное решение — либо переписать cleanup чтобы перечислять MinIO независимо,
либо настроить lifecycle-rule MinIO на префикс `processed/`.

Поднять локальный retention до 7 дней:
```bash
ssh atom@10.20.87.230 'echo -e "\nFILE_MAX_AGE_HOURS=168\nJOB_STATE_TTL_SECONDS=604800" >> ~/repos/streamcut/.env && docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d worker backend'
```

Опционально настроить MinIO lifecycle на удаление `processed/` через 7 дней (cleanup MinIO **до**
того как Redis истечёт):
```bash
mc ilm rule add sc/atome-videos --prefix processed/ --expire-days 7 --insecure
```

Cleanup-задача запускается по расписанию `cleanup_interval_hours` (Celery beat).

---

## Out of scope (future work)

- Migrate `processed/` and `downloads/` to MinIO (current scope: footage only)
- Raise `CELERY_CONCURRENCY` from 1 to 2 — only after observing VRAM usage <50% per job
- Migrate other stacks (`video-transcribe`, `dashboard`) to MinIO
- Fix nginx routing for `/api/local-*` (separate ticket)
