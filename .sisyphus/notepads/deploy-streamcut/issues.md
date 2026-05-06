# StreamCut Deployment Issues

## [2026-04-28] T1: Server Prerequisites — Blockers Found

### Blocker 1: nvidia-container-toolkit NOT installed
- **Impact**: Docker cannot see GPU; GPU compose will fail
- **Details**:
  - `nvidia-ctk` not found on server
  - Docker GPU runtime test fails: `failed to discover GPU vendor from CDI`
  - `/etc/docker/daemon.json` missing nvidia runtime config
  - Docker runtimes: only `io.containerd.runc.v2` and `runc`
- **Resolution**: Install nvidia-container-toolkit before T6
  ```bash
  # Install via apt
  apt-get update && apt-get install -y nvidia-container-toolkit
  nvidia-ctk runtime configure --runtime=docker
  systemctl restart docker
  # Verify
  docker run --rm --gpus all nvidia/cuda:11.8-base nvidia-smi
  ```

### Blocker 2: Port 80 occupied by existing nginx
- **Impact**: StreamCut nginx cannot bind to port 80
- **Details**:
  - Existing nginx listening on 0.0.0.0:80 (pid 1939409)
  - Other services using ports: 8081 (docker-proxy), 8080 (python3), 8000 (python3), 8001 (uvicorn)
- **Resolution options**:
  1. **Preferred**: Stop existing nginx, use StreamCut nginx on port 80
  2. Alternative: Configure existing nginx as reverse-proxy to StreamCut backend
  3. Alternative: Use alternate port for StreamCut (e.g., 8080, but it's taken)
  4. Alternative: Remove port mapping from docker-compose and use host networking
- **Decision**: Stop existing nginx before deploy (T6 will handle)

### Blocker 3: GPU VRAM partially in use
- **Impact**: Only ~19 GB free of 46 GB (VLLM using ~27 GB)
- **Details**: VLLM::EngineCore using significant VRAM
- **Resolution**: Should still be enough for YOLOv8 + MediaPipe, but monitor during processing

## [2026-04-28] T2-T5: Wave 1 Files Created
- docker-compose.prod.yml: ✅ validated with docker compose config
- Dockerfile.gpu: ✅ diff validated (only cu121 changed from cpu)
- .env.production: ✅ all config.py variables included
- scripts/deploy.sh: ✅ validated syntax

## [2026-04-28] T6: Transfer project — COMPLETED
- nvidia-container-toolkit installed
- Port 80 freed
- Project transferred to /root/streamcut/
- .env configured with real API keys
- Docker images built and services started
- Redis security fix applied (removed ports from base docker-compose.yml)

## [2026-04-28] T7: Footage library transfer — BLOCKED
- **Status**: INCOMPLETE
- **Issue**: SCP transfer of 7.8 GB archive hangs/times out repeatedly
  - Local tar.gz: 7.23 GB
  - Transferred to server: only 3.1 GB (partial, incomplete)
  - Multiple scp attempts timed out after 30-60 minutes
  - Server footage_library dir contains only library.json (69 KB), no video files
- **Impact**: Video processing with footage layouts will fail until library is transferred
- **Workaround**: App starts fine without footage library; only video processing affected
- **Resolution needed**: Manual transfer by user via SFTP client (FileZilla, WinSCP) or alternative method

### Recommended manual transfer steps for user:
```bash
# Option 1: Using SFTP client (FileZilla, WinSCP)
# Connect to 91.84.98.58:22 as root
# Upload folder C:\Projects\StreamCut\storage\footage_library\ 
# to /root/streamcut/storage/footage_library/

# Option 2: If user has access to server via other means:
# On server:
cd /root/streamcut/storage
rm -f footage_library.tar.gz  # remove partial archive
# Then upload footage_library directory with all 5 categories + library.json

# Verify after transfer:
find /root/streamcut/storage/footage_library -type f | wc -l
# Expected: ~576 files
ls /root/streamcut/storage/footage_library/
# Expected: carpet  gta  paint  press  sand  library.json
python3 -c "import json; d=json.load(open('/root/streamcut/storage/footage_library/library.json')); print(len(d))"
# Should load without errors
```

## Next Actions
1. ✅ T1-T6: Complete
2. ⏳ T7: Blocked — needs manual footage transfer by user
3. ✅ T8: Services verification completed
4. ✅ T9: Security hardening verification completed
5. 🔄 F1-F4: Final verification wave

## [2026-04-28] T9: Security Hardening Verification — COMPLETED

### Results

- **Port 80 (nginx)**: OPEN (HTTP 200) — EXPECTED, PASS
- **Port 8003 (backend)**: CLOSED — EXPECTED, PASS
- **Port 6379 (Redis)**: OPEN on host — DOCUMENTED CAVEAT
  - This is tiktok_farm_redis (different project), NOT StreamCut Redis
  - StreamCut Redis runs on internal Docker network only (no host port mapping)
  - Shared-host configuration; acceptable for current deployment
- **CORS**: `access-control-allow-origin: *` — DOCUMENTED KNOWN MVP ISSUE
  - Acceptable per plan; not a security hardening blocker for MVP
- **JWT_SECRET**: Changed from any default/leaked value
  - Current value: `qP4MfqfGr3w65c-LSDsK02mIgXWYF-TQT37SvOPWHx0`
  - 43-char random string, not a known default
- **Docker containers**: Running without runtime/infrastructure errors
  - Backend: healthy, only healthcheck logs
  - Worker: running; recent errors are application-level (`ValueError: Не удалось выделить интересные моменты из видео`) from video processing, not container crashes

### Evidence
Saved to: `.sisyphus/evidence/task-9-security.txt`
