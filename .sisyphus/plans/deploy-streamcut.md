# Deploy StreamCut to Production Server

## TL;DR

> **Quick Summary**: Deploy StreamCut video processing app to Ubuntu server (91.84.98.58) using Docker Compose with GPU support, production-grade security (close exposed ports), and CUDA PyTorch for GPU acceleration.
> 
> **Deliverables**:
> - Production docker-compose overlay (`docker-compose.prod.yml`)
> - GPU-enabled Dockerfile (`Dockerfile.gpu`)
> - Deployment script with prerequisite validation (`scripts/deploy.sh`)
> - Production .env template (`.env.production`)
> - Running StreamCut instance accessible at http://91.84.98.58
> 
> **Estimated Effort**: Medium
> **Parallel Execution**: YES - 3 waves
> **Critical Path**: T1 (prerequisites) → T3 (Dockerfile.gpu) → T5 (build) → T6 (deploy) → T7 (verify)

---

## Context

### Original Request
Deploy StreamCut to a remote Ubuntu server with GPU, accessible via HTTP by IP address.

### Interview Summary
**Key Discussions**:
- Server: Ubuntu/Debian, 8+ RAM, GPU available, Docker + Docker Compose installed
- Access: HTTP by IP (no HTTPS/domain initially)
- .env: Copied as-is with project (API keys in .gitignore)
- Footage library: 7.8 GB, transfer via rsync
- Verification: Manual browser testing accepted, but agent-executed QA also required

**Research Findings**:
- Docker Compose has 4 services: redis, backend, worker, nginx
- GPU variant `docker-compose.gpu.yml` exists but uses CPU-only PyTorch — MAJOR BUG
- Redis port 6379 and backend port 8003 are exposed to the internet — SECURITY HOLE
- Dev config uses `--reload` and `./backend:/app` volume mount — must remove for production
- OAuth (YouTube/TikTok) requires HTTPS redirect URIs — will NOT work on HTTP

### Metis Review
**Critical Issues Found (addressed in plan)**:
- Exposed Redis/backend ports must be closed in production
- PyTorch must be CUDA version for GPU acceleration to work
- `--reload` and dev volume mounts must be removed
- JWT_SECRET and API keys were exposed in chat — must be regenerated
- Redis needs persistent volume for data survival across restarts
- nvidia-container-toolkit must be verified on server before deploy

---

## Work Objectives

### Core Objective
Deploy StreamCut to production server with GPU support, properly secured, and fully functional for video processing.

### Concrete Deliverables
- `docker-compose.prod.yml` — production overlay removing dev configs, closing exposed ports
- `Dockerfile.gpu` — CUDA-enabled PyTorch Dockerfile for GPU worker
- `.env.production` — production environment template with corrected values
- `scripts/deploy.sh` — deployment script with prerequisite validation
- Running, verified StreamCut instance at http://91.84.98.58

### Definition of Done
- [ ] All 4 Docker containers running (redis, backend, worker, nginx)
- [ ] Health endpoint responds: `curl http://91.84.98.58/api/health` → 200
- [ ] Frontend loads: `curl http://91.84.98.58/` → 200
- [ ] Redis NOT externally accessible: port 6379 connection refused
- [ ] Backend NOT directly accessible: port 8003 connection refused
- [ ] GPU available in worker container
- [ ] Video processing job completes successfully
- [ ] Footage library accessible (576 files in 5 categories)

### Must Have
- Production security: Redis/backend ports closed, long JWT_SECRET
- GPU-CUDA PyTorch in worker for YOLOv8/MediaPipe acceleration
- APP_BASE_URL set to http://91.84.98.58
- Redis data persistence across container restarts
- Deployment prerequisite validation (Docker, GPU toolkit, disk space)

### Must NOT Have (Guardrails)
- No Redis port 6379 exposed to the internet
- No backend port 8003 exposed to the internet
- No `--reload` in production uvicorn command
- No `./backend:/app` dev volume mount in production
- No `.env` files with real secrets committed to git
- No HTTPS/SSL setup (explicitly out of scope)
- No CI/CD pipeline (explicitly out of scope)
- No monitoring/alerting setup (explicitly out of scope)
- No MinIO/S3 object storage setup (explicitly out of scope)
- OAuth publishing (YouTube/TikTok) documented as non-functional on HTTP (requires HTTPS)
- No reuse of leaked JWT_SECRET or API keys from chat

---

## Verification Strategy (MANDATORY)

> **ZERO HUMAN INTERVENTION** — ALL verification is agent-executed. No exceptions.

### Test Decision
- **Infrastructure exists**: NO (no project-level tests for deployment)
- **Automated tests**: NONE (deployment task, not code changes)
- **Framework**: None
- **QA Method**: Agent-executed bash commands via SSH

### QA Policy
Every task includes agent-executed QA scenarios. Evidence saved to `.sisyphus/evidence/task-{N}-{scenario-slug}.{ext}`.

- **Infrastructure**: Use Bash (SSH commands) — verify services, ports, health, GPU
- **Security**: Use Bash (curl/nc) — verify ports are closed, no external access
- **Application**: Use Bash (curl) — API endpoints respond correctly
- **Video Processing**: Use Bash (curl) — submit job, poll status, verify completion

---

## Execution Strategy

### Parallel Execution Waves

```
Wave 1 (Start Immediately - prerequisite validation + file creation):
├── Task 1: Server prerequisite validation [quick]
├── Task 2: Create docker-compose.prod.yml [quick]
├── Task 3: Create Dockerfile.gpu with CUDA PyTorch [unspecified-high]
├── Task 4: Create .env.production template [quick]
└── Task 5: Create deploy.sh script [quick]

Wave 2 (After Wave 1 - transfer + build):
├── Task 6: Transfer project to server + build images [deep]
└── Task 7: Transfer footage library (7.8 GB) [deep]

Wave 3 (After Wave 2 - deploy + verify):
├── Task 8: Start services and verify deployment [deep]
└── Task 9: Security hardening verification [unspecified-high]

Wave FINAL (After ALL tasks — 4 parallel reviews):
├── Task F1: Plan compliance audit (oracle)
├── Task F2: Code quality review (unspecified-high)
├── Task F3: Real manual QA (unspecified-high)
└── Task F4: Scope fidelity check (deep)
→ Present results → Get explicit user okay

Critical Path: T1 → T3 → T6 → T8 → T9 → F1-F4 → user okay
Parallel Speedup: ~40% faster than sequential
Max Concurrent: 5 (Wave 1)
```

### Dependency Matrix

| Task | Depends On | Blocks | Wave |
|------|-----------|--------|------|
| 1 | - | 6, 7, 8 | 1 |
| 2 | - | 6 | 1 |
| 3 | - | 6 | 1 |
| 4 | - | 6 | 1 |
| 5 | 1, 2, 3, 4 | 6 | 1 |
| 6 | 1, 2, 3, 4, 5 | 8 | 2 |
| 7 | 1 | - | 2 |
| 8 | 6 | 9, F3 | 3 |
| 9 | 8 | - | 3 |

### Agent Dispatch Summary

- **Wave 1**: 5 tasks — T1 `quick`, T2 `quick`, T3 `unspecified-high`, T4 `quick`, T5 `quick`
- **Wave 2**: 2 tasks — T6 `deep`, T7 `deep`
- **Wave 3**: 2 tasks — T8 `deep`, T9 `unspecified-high`
- **FINAL**: 4 tasks — F1 `oracle`, F2 `unspecified-high`, F3 `unspecified-high`, F4 `deep`

---

## TODOs

---

- [x] 1. Server Prerequisite Validation

  **What to do**:
  - SSH to server at 91.84.98.58 and run prerequisite checks:
  - Verify Docker Compose v2+: `docker compose version`
  - Verify nvidia-container-toolkit: `nvidia-smi` + `docker run --rm --gpus all nvidia/cuda:11.8-base nvidia-smi`
  - Verify disk space: `df -h` (need 50+ GB free for images + footage + data)
  - Verify RAM: `free -h` (8+ GB)
  - Verify port 80 is available: `ss -tlnp | grep :80`
  - Check firewall status: `ufw status` or `iptables -L`
  - Record all findings in a structured report

  **Must NOT do**:
  - Install anything on the server yet
  - Modify any configuration
  - Store credentials in any file

  **Recommended Agent Profile**:
  - **Category**: `quick`
    - Reason: Simple validation commands, one-time checks
  - **Skills**: []
  - **Skills Evaluated but Omitted**:
    - `playwright`: Not needed — no browser testing in this task

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Tasks 2, 3, 4, 5)
  - **Blocks**: Tasks 6, 7, 8
  - **Blocked By**: None (can start immediately)

  **References**:

  **Pattern References**:
  - `docker-compose.yml` — Current compose configuration to understand service structure
  - `docker-compose.gpu.yml` — GPU overlay configuration to understand GPU requirements

  **Why Each Reference Matters**:
  - `docker-compose.yml`: Understand which services run and their port mappings
  - `docker-compose.gpu.yml`: Check GPU device reservations and runtime requirements

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Server has Docker Compose v2+
    Tool: Bash (SSH)
    Preconditions: SSH access to 91.84.98.58
    Steps:
      1. SSH to server: `ssh root@91.84.98.58 "docker compose version"`
      2. Parse output for version number >= 2.0
    Expected Result: Version string like "Docker Compose version v2.XX.X"
    Failure Indicators: "docker-compose" (v1 format) or "command not found"
    Evidence: .sisyphus/evidence/task-1-docker-version.txt

  Scenario: Server has GPU toolkit
    Tool: Bash (SSH)
    Preconditions: SSH access to 91.84.98.58
    Steps:
      1. SSH: `ssh root@91.84.98.58 "nvidia-smi"`
      2. Verify GPU is listed
      3. SSH: `ssh root@91.84.98.58 "docker run --rm --gpus all nvidia/cuda:11.8-base nvidia-smi"`
      4. Verify GPU accessible from Docker
    Expected Result: nvidia-smi shows GPU info; Docker container can access GPU
    Failure Indicators: "command not found" or "could not find device"
    Evidence: .sisyphus/evidence/task-1-gpu-check.txt

  Scenario: Server has sufficient disk space
    Tool: Bash (SSH)
    Preconditions: SSH access
    Steps:
      1. SSH: `ssh root@91.84.98.58 "df -h /"`
      2. Verify >= 50 GB free
    Expected Result: Free space >= 50 GB
    Failure Indicators: Less than 50 GB available
    Evidence: .sisyphus/evidence/task-1-disk-space.txt
  ```

  **Commit**: NO (validation only, no code changes)

---

- [x] 2. Create docker-compose.prod.yml

  **What to do**:
  - Create `docker-compose.prod.yml` as a Docker Compose overlay file that:
    - Removes `ports: "6379:6379"` from redis service (close Redis to internet)
    - Changes backend port mapping from `"8003:8000"` to `"127.0.0.1:8003:8000"` (localhost only)
    - Removes `./backend:/app` volume mount from backend service (no dev live-reload)
    - Removes `./backend:/app` volume mount from worker service (no dev live-reload)
    - Removes `--reload` from backend command (production should NOT auto-reload)
    - Adds `redis-data:/data` volume to redis service for data persistence
    - Adds `restart: unless-stopped` to all services for auto-restart on reboot
  - This file will be used with: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml up -d`

  **Must NOT do**:
  - Modify the existing `docker-compose.yml` or `docker-compose.gpu.yml`
  - Add HTTPS/SSL configuration
  - Add monitoring or logging services
  - Change service names

  **Recommended Agent Profile**:
  - **Category**: `quick`
    - Reason: Small config file, well-defined structure
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Tasks 1, 3, 4, 5)
  - **Blocks**: Task 6
  - **Blocked By**: None (can start immediately)

  **References**:

  **Pattern References**:
  - `docker-compose.yml` — Base compose file to understand service structure and what to override
  - `docker-compose.gpu.yml` — GPU overlay to understand the layering pattern

  **Why Each Reference Matters**:
  - `docker-compose.yml`: The prod overlay must match the exact service names and structures defined here
  - `docker-compose.gpu.yml`: This file demonstrates the overlay pattern — prod.yml should follow the same approach

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Prod overlay removes dev configs and closes ports
    Tool: Bash
    Preconditions: docker-compose.prod.yml exists
    Steps:
      1. Validate YAML: `docker compose -f docker-compose.yml -f docker-compose.prod.yml config`
      2. Verify Redis has NO ports mapping: check that "6379:6379" is NOT in the merged config
      3. Verify backend port is localhost-only: check "127.0.0.1:8003:8000" in merged config
      4. Verify NO "./backend:/app" volume mount in backend or worker
      5. Verify NO "--reload" in backend command
      6. Verify redis-data volume exists
      7. Verify all services have restart: unless-stopped
    Expected Result: Merged config validates, all overrides applied
    Failure Indicators: YAML parse error, or dev configs still present
    Evidence: .sisyphus/evidence/task-2-prod-overlay-validation.txt
  ```

  **Commit**: YES (groups with 3, 4, 5)
  - Message: `feat(deploy): add production docker-compose overlay and gpu dockerfile`
  - Files: `docker-compose.prod.yml`, `Dockerfile.gpu`, `.env.production`, `scripts/deploy.sh`
  - Pre-commit: `cd backend && python -c "import yaml; yaml.safe_load(open('../docker-compose.prod.yml'))"` (validate YAML syntax)

---

- [x] 3. Create Dockerfile.gpu with CUDA PyTorch

  **What to do**:
  - Create `backend/Dockerfile.gpu` based on the existing `backend/Dockerfile` but with:
    - Install CUDA version of PyTorch instead of CPU-only: `pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121`
    - Add CUDA runtime dependency hints
    - Keep all other installations the same (ffmpeg, requirements.txt, YOLO model download, etc.)
  - The GPU Dockerfile should be identical to the regular Dockerfile EXCEPT for the PyTorch install step
  - Build context remains `./backend` (same as existing Dockerfile)

  **Must NOT do**:
  - Modify the existing `backend/Dockerfile` (it's used for CPU builds)
  - Add unnecessary dependencies
  - Change the build context

  **Recommended Agent Profile**:
  - **Category**: `unspecified-high`
    - Reason: Requires understanding Docker, CUDA, and PyTorch installation differences
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Tasks 1, 2, 4, 5)
  - **Blocks**: Task 6
  - **Blocked By**: None (can start immediately)

  **References**:

  **Pattern References**:
  - `backend/Dockerfile` — The existing Dockerfile to base the GPU version on, line by line
  - `backend/requirements.txt` — Dependencies that must still be installed

  **Why Each Reference Matters**:
  - `backend/Dockerfile`: Must replicate ALL steps exactly, only changing PyTorch install source
  - `backend/requirements.txt`: Need to ensure torch is NOT in requirements.txt (to avoid conflict with manual install), or handle version compatibility

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Dockerfile.gpu builds successfully with CUDA PyTorch
    Tool: Bash
    Preconditions: Dockerfile.gpu exists in backend/
    Steps:
      1. `cd backend && docker build -f Dockerfile.gpu -t streamcut-gpu-test .`
      2. Verify build completes without errors
      3. Run: `docker run --rm streamcut-gpu-test python -c "import torch; print(torch.cuda.is_available()); print(torch.__version__)"`
      4. Verify output shows CUDA version (e.g., "2.x.x+cu121")
    Expected Result: Build succeeds, torch.cuda.is_available() depends on GPU availability at runtime but version shows CUDA suffix
    Failure Indicators: Build fails, or torch version shows CPU-only (no +cu suffix)
    Evidence: .sisyphus/evidence/task-3-dockerfile-gpu-build.txt

  Scenario: Dockerfile.gpu matches base Dockerfile except PyTorch install
    Tool: Bash
    Preconditions: Both Dockerfile and Dockerfile.gpu exist
    Steps:
      1. Diff the two files: verify ONLY the PyTorch install line differs
      2. Verify all other lines (ffmpeg, git install, requirements, model download, etc.) are identical
    Expected Result: Only PyTorch-related lines differ between the two files
    Failure Indicators: Other steps missing or different
    Evidence: .sisyphus/evidence/task-3-dockerfile-diff.txt
  ```

  **Commit**: YES (groups with 2, 4, 5)
  - Message: `feat(deploy): add production docker-compose overlay and gpu dockerfile`
  - Files: `docker-compose.prod.yml`, `Dockerfile.gpu`, `.env.production`, `scripts/deploy.sh`

---

- [x] 4. Create .env.production Template

  **What to do**:
  - Create `.env.production` file (template) with:
    - `APP_BASE_URL=http://91.84.98.58` (changed from localhost)
    - `JWT_SECRET=<GENERATE_NEW>` — placeholder for a new randomly generated secret
    - All other values same as existing `.env` but with placeholder markers for API keys
    - Add comment at top: "Production environment - copy to .env on server and fill in real values"
  - Generate a new random JWT_SECRET using `python -c "import secrets; print(secrets.token_urlspec(32))"`
  - Add `.env.production.example` to git (the template), NOT the real .env with secrets
  - Add comments explaining each variable

  **Must NOT do**:
  - Include real API keys in any file committed to git
  - Reuse the JWT_SECRET from the existing .env (it was exposed in chat)
  - Include HTTPS URLs (OAuth won't work on HTTP, document this)

  **Recommended Agent Profile**:
  - **Category**: `quick`
    - Reason: Small config file creation
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Tasks 1, 2, 3, 5)
  - **Blocks**: Task 6
  - **Blocked By**: None (can start immediately)

  **References**:

  **Pattern References**:
  - `.env` — Current env file with all variable names (but NOT their values)
  - `backend/config.py` — Pydantic Settings class that defines all env vars and their defaults

  **Why Each Reference Matters**:
  - `.env`: Lists all env var names that must be present in production
  - `backend/config.py`: Documents default values, types, and which vars are required vs optional

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Production env template has all required variables
    Tool: Bash
    Preconditions: .env.production exists
    Steps:
      1. Extract variable names from .env.production
      2. Compare against config.py's Settings class fields
      3. Verify APP_BASE_URL is set to http://91.84.98.58
      4. Verify JWT_SECRET is a placeholder (not real secret)
      5. Verify file is not empty and has comments
    Expected Result: All config.py fields have corresponding entries in .env.production
    Failure Indicators: Missing variables, real API keys in file, wrong APP_BASE_URL
    Evidence: .sisyphus/evidence/task-4-env-template.txt
  ```

  **Commit**: YES (groups with 2, 3, 5)
  - Message: `feat(deploy): add production docker-compose overlay and gpu dockerfile`
  - Files: `docker-compose.prod.yml`, `Dockerfile.gpu`, `.env.production`, `scripts/deploy.sh`

---

- [x] 5. Create Deployment Script

  **What to do**:
  - Create `scripts/deploy.sh` that:
    1. Checks prerequisites: Docker Compose v2+, nvidia-container-toolkit, disk space (50+ GB free), RAM (8+ GB)
    2. Validates .env file exists with required variables (APP_BASE_URL, JWT_SECRET, at least one AI provider key)
    3. Creates storage subdirectories if they don't exist: downloads, processed, temp, cache, footage_library
    4. Builds Docker images using: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml build`
    5. Starts services: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml up -d`
    6. Waits for backend health: polls `http://localhost:8000/health` until 200 or timeout (60s)
    7. Prints status: `docker compose ps` + health check results
  - Make script executable: `chmod +x scripts/deploy.sh`
  - Add clear comments and error messages

  **Must NOT do**:
  - Include SSH commands or credentials in the script
  - Include .env file creation (user copies manually)
  - Include footage library transfer (separate task)
  - Add monitoring or CI/CD

  **Recommended Agent Profile**:
  - **Category**: `quick`
    - Reason: Standard deployment script, well-defined steps
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES (but logically should wait for T1 results for accurate prerequisite check commands)
  - **Parallel Group**: Wave 1
  - **Blocks**: Task 6
  - **Blocked By**: None (prerequisite checks are generic)

  **References**:

  **Pattern References**:
  - `docker-compose.yml` — Service names and structure for compose commands
  - `docker-compose.gpu.yml` — GPU overlay to include in compose command
  - `backend/config.py` — Required env vars for validation check

  **Why Each Reference Matters**:
  - `docker-compose.yml`: Service names must match in deploy script
  - `docker-compose.gpu.yml`: Must be included in compose command sequence
  - `backend/config.py`: Lists required env vars for validation step

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Deploy script validates prerequisites before proceeding
    Tool: Bash
    Preconditions: scripts/deploy.sh exists and is executable
    Steps:
      1. Run: `bash scripts/deploy.sh --dry-run` (if supported) or inspect script logic
      2. Verify script checks for: Docker Compose, nvidia-container-toolkit, disk space, .env existence
      3. Verify script uses compose file stacking: docker-compose.yml + gpu + prod
      4. Verify script has health check polling with timeout
    Expected Result: Script contains all prerequisite checks and proper compose command
    Failure Indicators: Missing checks, wrong compose command, no health check
    Evidence: .sisyphus/evidence/task-5-deploy-script-validation.txt
  ```

  **Commit**: YES (groups with 2, 3, 4)
  - Message: `feat(deploy): add production docker-compose overlay and gpu dockerfile`
  - Files: `docker-compose.prod.yml`, `Dockerfile.gpu`, `.env.production`, `scripts/deploy.sh`

---

- [x] 6. Transfer Project and Build Images

  **What to do**:
  - Transfer project files from local machine to server:
    ```bash
    # Transfer project (excluding .git, node_modules, __pycache__, storage/cache, storage/downloads, storage/processed, storage/temp)
    rsync -avz --progress \
      --exclude='.git' \
      --exclude='node_modules' \
      --exclude='__pycache__' \
      --exclude='storage/cache' \
      --exclude='storage/downloads' \
      --exclude='storage/processed' \
      --exclude='storage/temp' \
      ./ root@91.84.98.58:/opt/streamcut/
    ```
  - On server:
    ```bash
    # Copy .env.production to .env and fill in real API keys
    cp .env.production .env
    # Edit .env with real values (user will do this manually)
    # Create storage subdirs
    mkdir -p storage/{downloads,processed,temp,cache,footage_library}
    ```
  - Build Docker images:
    ```bash
    docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml build
    ```
  - IMPORTANT: The user must manually edit `.env` on the server with their real API keys
  - Consider changing the leaked JWT_SECRET and any exposed API keys

  **Must NOT do**:
  - Transfer `.env` with real secrets via rsync (user must set up manually)
  - Transfer `storage/downloads`, `storage/processed`, `storage/temp`, `storage/cache` (temporary data, not needed)
  - Skip the footage library (that's Task 7)
  - Start services yet (just build)

  **Recommended Agent Profile**:
  - **Category**: `deep`
    - Reason: Multi-step process with rsync, remote commands, and Docker build
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO (depends on Tasks 1-5)
  - **Parallel Group**: Wave 2 (with Task 7)
  - **Blocks**: Task 8
  - **Blocked By**: Tasks 1, 2, 3, 4, 5

  **References**:

  **Pattern References**:
  - `docker-compose.yml` — Build contexts and Dockerfile references
  - `backend/Dockerfile` — Understand build steps for approximate build time estimation
  - `backend/Dockerfile.gpu` — The new GPU Dockerfile

  **Why Each Reference Matters**:
  - `docker-compose.yml`: Defines which Dockerfile each service uses and build context
  - `backend/Dockerfile`: Long build (PyTorch, YOLO model download) — needs patience
  - `backend/Dockerfile.gpu`: Even longer build (CUDA PyTorch) — critical path

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Project files transferred and images built
    Tool: Bash (SSH)
    Preconditions: Tasks 1-5 complete, SSH access to server
    Steps:
      1. SSH: `ls -la /opt/streamcut/` — verify project structure
      2. SSH: `ls -la /opt/streamcut/storage/` — verify storage dirs exist
      3. SSH: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml config` — validate merged config
      4. SSH: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml build` — build images
      5. SSH: `docker images | grep streamcut` — verify images exist
    Expected Result: All files present, storage dirs created, all 4 Docker images built
    Failure Indicators: Missing files, build errors, images not found
    Evidence: .sisyphus/evidence/task-6-transfer-build.txt

  Scenario: Production env configured correctly
    Tool: Bash (SSH)
    Preconditions: .env.production copied to .env and edited
    Steps:
      1. SSH: `grep APP_BASE_URL /opt/streamcut/.env` — verify http://91.84.98.58
      2. SSH: `grep JWT_SECRET /opt/streamcut/.env` — verify NOT empty, NOT the original leaked value
      3. SSH: `grep OPENAI_API_KEY /opt/streamcut/.env` — verify starts with sk-
    Expected Result: APP_BASE_URL points to server IP, JWT_SECRET is new, API keys present
    Failure Indicators: Missing env vars, wrong URLs, empty secrets
    Evidence: .sisyphus/evidence/task-6-env-config.txt
  ```

  **Commit**: NO (deployment task, no code changes)

---

- [x] 7. Transfer Footage Library

  **What to do**:
  - Transfer the 7.8 GB footage library from local machine to server using rsync with checksum verification:
    ```bash
    rsync -avz --checksum --progress \
      ./storage/footage_library/ \
      root@91.84.98.58:/opt/streamcut/storage/footage_library/
    ```
  - Verify transfer:
    ```bash
    # Count files
    ssh root@91.84.98.58 "find /opt/streamcut/storage/footage_library -type f | wc -l"
    # Expected: 576 files
    # Verify library.json integrity
    ssh root@91.84.98.58 "python -c 'import json; json.load(open(\"/opt/streamcut/storage/footage_library/library.json\")); print(\"OK\")'"
    ```
  - Verify each category directory has content:
    ```bash
    ssh root@91.84.98.58 "ls /opt/streamcut/storage/footage_library/"
    # Expected: carpet, gta, paint, press, sand (5 dirs)
    ```

  **Must NOT do**:
  - Skip checksum verification (corrupted footage = silent rendering failures)
  - Transfer cache/downloads/processed/temp (those are temporary, empty on fresh deploy)
  - Use scp without resume capability (rsync supports resume on interrupted transfers)

  **Recommended Agent Profile**:
  - **Category**: `deep`
    - Reason: Large file transfer with verification, potential network issues
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES (can run alongside Task 6 build)
  - **Parallel Group**: Wave 2
  - **Blocks**: None (footage only needed for video processing, not startup)
  - **Blocked By**: Task 1 (prerequisites must pass)

  **References**:

  **Pattern References**:
  - `storage/footage_library/library.json` — The manifest that references all footage clips
  - `backend/services/footage_library.py` — Code that reads the library, to understand expected format

  **Why Each Reference Matters**:
  - `library.json`: Must be intact for the footage library to work; verify after transfer
  - `footage_library.py`: Defines the expected directory structure and file format

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Footage library transferred with all 576 files
    Tool: Bash (SSH)
    Preconditions: rsync transfer complete
    Steps:
      1. SSH: `find /opt/streamcut/storage/footage_library -type f | wc -l`
      2. Verify count equals 576 (or close, allow ±5 for OS file count differences)
      3. SSH: `ls /opt/streamcut/storage/footage_library/`
      4. Verify 5 category directories: carpet, gta, paint, press, sand
      5. SSH: `python3 -c "import json; d=json.load(open('/opt/streamcut/storage/footage_library/library.json')); print(len(d))"`
      6. Verify library.json loads without errors
    Expected Result: 576 files, 5 category dirs, library.json parses correctly
    Failure Indicators: Missing categories, wrong file count, JSON parse error
    Evidence: .sisyphus/evidence/task-7-footage-transfer.txt

  Scenario: Footage files are not corrupted
    Tool: Bash (SSH)
    Preconditions: rsync --checksum transfer complete
    Steps:
      1. SSH: `file /opt/streamcut/storage/footage_library/carpet/*.mp4 | head -5`
      2. Verify files show as "ISO Media, MP4" or similar video format
      3. SSH: `du -sh /opt/streamcut/storage/footage_library/`
      4. Verify total size is approximately 7.8 GB
    Expected Result: Files are valid MP4 format, total size ~7.8 GB
    Failure Indicators: "data" or "empty" file types, size significantly different from 7.8 GB
    Evidence: .sisyphus/evidence/task-7-footage-integrity.txt
  ```

  **Commit**: NO (deployment task, no code changes)

---

- [x] 8. Start Services and Verify Deployment

  **What to do**:
  - Start all services:
    ```bash
    cd /opt/streamcut
    docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml up -d
    ```
  - Wait for backend health check:
    ```bash
    # Poll health endpoint until 200 or timeout
    for i in $(seq 1 30); do
      if curl -s http://localhost:8000/health | grep -q "ok"; then
        echo "Backend healthy!"
        break
      fi
      echo "Waiting... ($i/30)"
      sleep 2
    done
    ```
  - Verify all containers running: `docker compose ps`
  - Verify frontend accessible: `curl -s -o /dev/null -w "%{http_code}" http://91.84.98.58/`
  - Verify API accessible: `curl http://91.84.98.58/api/health`
  - Submit a test job and verify processing:
    ```bash
    curl -X POST http://91.84.98.58/api/jobs \
      -H "Content-Type: application/json" \
      -d '{"url":"https://www.youtube.com/watch?v=dQw4w9WgXcQ"}'
    ```
  - Poll job status until completion or reasonable timeout

  **Must NOT do**:
  - Start services before Tasks 6 and 7 are complete
  - Use `docker compose up` without `-d` (foreground mode)
  - Skip health check polling

  **Recommended Agent Profile**:
  - **Category**: `deep`
    - Reason: Complex verification, multiple service coordination, potential debugging
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO (depends on Tasks 6, 7)
  - **Parallel Group**: Wave 3
  - **Blocks**: Task 9
  - **Blocked By**: Tasks 6, 7

  **References**:

  **Pattern References**:
  - `docker-compose.yml` — Service names and health check configuration
  - `backend/main.py` — Health endpoint route and response format

  **Why Each Reference Matters**:
  - `docker-compose.yml`: Defines health check and startup order
  - `backend/main.py`: Defines /health endpoint response format for verification

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: All services start and pass health checks
    Tool: Bash (SSH)
    Preconditions: Tasks 6 and 7 complete, .env configured
    Steps:
      1. SSH: `cd /opt/streamcut && docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml up -d`
      2. Wait 30 seconds for startup
      3. SSH: `docker compose ps` — verify all 4 services (redis, backend, worker, nginx) are "Up"
      4. SSH: `curl -s http://localhost:8000/health` — verify backend responds with {"status":"ok"} or similar
      5. From local machine: `curl -s http://91.84.98.58/api/health` — verify external access
      6. From local machine: `curl -s -o /dev/null -w "%{http_code}" http://91.84.98.58/` — verify frontend returns 200
    Expected Result: All 4 containers Up, health endpoint responds, frontend loads
    Failure Indicators: Any container not Up, health endpoint doesn't respond, frontend 404
    Evidence: .sisyphus/evidence/task-8-services-health.txt

  Scenario: Video processing job works end-to-end
    Tool: Bash (curl)
    Preconditions: All services running, backend healthy
    Steps:
      1. Submit job: `curl -X POST http://91.84.98.58/api/jobs -H "Content-Type: application/json" -d '{"url":"https://www.youtube.com/watch?v=dQw4w9WgXcQ"}'`
      2. Parse response for job_id
      3. Poll status: `curl http://91.84.98.58/api/jobs/{job_id}` every 30 seconds
      4. Verify status progresses through steps: download → transcribe → analyze → cut → reframe → render → publish
      5. Verify final status is "completed" or reaches "render" step
    Expected Result: Job accepted, status progresses through processing steps
    Failure Indicators: Job not accepted, status stuck, or worker errors
    Evidence: .sisyphus/evidence/task-8-e2e-processing.txt
  ```

  **Commit**: NO (deployment task, no code changes)

---

- [x] 9. Security Hardening Verification

  **What to do**:
  - Verify security measures are in place:
    ```bash
    # 1. Redis NOT externally accessible
    nc -zv 91.84.98.58 6379 — should fail/timeout
    
    # 2. Backend NOT directly accessible on 8003
    nc -zv 91.84.98.58 8003 — should fail/timeout
    
    # 3. Only port 80 is open
    # (port 80 should respond, 6379 and 8003 should not)
    
    # 4. Verify CORS is documented as open (for now)
    curl -s -I -X OPTIONS http://91.84.98.58/api/health \
      -H "Origin: http://evil.example.com" | grep -i "access-control"
    ```
  - Document known security considerations:
    - OAuth publishing (YouTube/TikTok) requires HTTPS — NOT functional on HTTP
    - CORS is open (`*`) — acceptable for MVP but should be locked down for production
    - JWT_SECRET must be changed from the leaked value
    - API keys must be rotated since they were shared in chat
  - Verify Docker containers are running as expected:
    ```bash
    docker compose ps — all should be running
    docker compose logs backend — check for errors
    docker compose logs worker — check for errors
    ```

  **Must NOT do**:
  - Change CORS configuration (document as known issue)
  - Add HTTPS (out of scope)
  - Add firewall rules (server admin responsibility, but document recommendations)

  **Recommended Agent Profile**:
  - **Category**: `unspecified-high`
    - Reason: Security verification requires careful checking
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO (depends on Task 8)
  - **Parallel Group**: Wave 3 (after Task 8)
  - **Blocks**: None (final verification)
  - **Blocked By**: Task 8

  **References**:

  **Pattern References**:
  - `docker-compose.prod.yml` — The production overlay that should have closed ports
  - `backend/main.py` — CORS configuration and health endpoint

  **Why Each Reference Matters**:
  - `docker-compose.prod.yml`: Must verify port overrides are in effect
  - `backend/main.py`: CORS setting to document as known issue

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Redis is NOT externally accessible
    Tool: Bash
    Preconditions: Services running on remote server
    Steps:
      1. From local machine: `nc -zv -w 3 91.84.98.58 6379`
      2. Verify connection is refused or times out
    Expected Result: Connection refused or timeout — Redis port is closed to external access
    Failure Indicators: Connection succeeds — Redis is exposed to the internet
    Evidence: .sisyphus/evidence/task-9-redis-sec.txt

  Scenario: Backend is NOT directly accessible on port 8003
    Tool: Bash
    Preconditions: Services running
    Steps:
      1. From local machine: `nc -zv -w 3 91.84.98.58 8003`
      2. Verify connection is refused or times out
    Expected Result: Connection refused — backend port is localhost-only
    Failure Indicators: Connection succeeds — backend is exposed to the internet
    Evidence: .sisyphus/evidence/task-9-backend-sec.txt

  Scenario: Frontend and API are accessible through nginx
    Tool: Bash (curl)
    Preconditions: Services running
    Steps:
      1. `curl -s -o /dev/null -w "%{http_code}" http://91.84.98.58/` — expect 200
      2. `curl -s http://91.84.98.58/api/health` — expect JSON with status ok
      3. `curl -s -o /dev/null -w "%{http_code}" http://91.84.98.58/storage/` — expect 200 or 403 (not 404)
    Expected Result: Frontend loads, API responds, storage path exists
    Failure Indicators: Any endpoint returns 502, 404, or connection refused
    Evidence: .sisyphus/evidence/task-9-accessibility.txt
  ```

  **Commit**: NO (verification task, no code changes)

---

## Final Verification Wave (MANDATORY — after ALL implementation tasks)

> 4 review agents run in PARALLEL. ALL must APPROVE. Present consolidated results to user and get explicit "okay" before completing.

- [x] F1. **Plan Compliance Audit** — `oracle`
  Read the plan end-to-end. For each "Must Have": verify implementation exists (read file, curl endpoint, run command). For each "Must NOT Have": search codebase for forbidden patterns — reject with file:line if found. Check evidence files exist in .sisyphus/evidence/. Compare deliverables against plan.
  Output: `Must Have [N/N] | Must NOT Have [N/N] | Tasks [N/N] | VERDICT: APPROVE/REJECT`

- [x] F2. **Code Quality Review** — `unspecified-high`
  Review `docker-compose.prod.yml`, `Dockerfile.gpu`, `.env.production`, `scripts/deploy.sh` for: YAML syntax errors, Docker best practices (no root user in containers where possible), shell script safety (set -euo pipefail), env var correctness. Check that prod overlay correctly removes dev configs.
  Output: `Files [N clean/N issues] | VERDICT`

- [x] F3. **Real Manual QA** — `unspecified-high`
  Execute ALL QA scenarios from Tasks 1-9 on the live deployment. Follow exact steps, capture evidence for each. Test cross-service integration: submit a video processing job, verify it completes. Test edge cases: submit without auth, submit invalid URL, check worker logs for errors.
  Output: `Scenarios [N/N pass] | Integration [N/N] | Edge Cases [N tested] | VERDICT`

- [x] F4. **Scope Fidelity Check** — `deep`
  For each task: read "What to do", verify actual deployment matches spec. Check "Must NOT do" compliance: Redis port closed, backend port localhost-only, no --reload, no dev mounts, no secrets in git. Detect anything built beyond what was specified.
  Output: `Tasks [N/N compliant] | Contamination [CLEAN/N issues] | Unaccounted [CLEAN/N files] | VERDICT`

---

## Commit Strategy

- **1**: `feat(deploy): add production docker-compose overlay and gpu dockerfile` — docker-compose.prod.yml, Dockerfile.gpu, .env.production, scripts/deploy.sh

---

## Success Criteria

### Verification Commands
```bash
# All containers running
ssh root@91.84.98.58 "cd /opt/streamcut && docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml ps"

# Health endpoint
curl -s http://91.84.98.58/api/health

# Frontend loads
curl -s -o /dev/null -w "%{http_code}" http://91.84.98.58/

# Redis NOT exposed
nc -zv -w 3 91.84.98.58 6379  # Should fail

# Backend NOT directly accessible
nc -zv -w 3 91.84.98.58 8003  # Should fail

# GPU available in worker
ssh root@91.84.98.58 "cd /opt/streamcut && docker compose exec worker python -c 'import torch; print(torch.cuda.is_available())'"
```

### Final Checklist
- [ ] All "Must Have" present
- [ ] All "Must NOT Have" absent
- [ ] Docker compose config validates
- [ ] Frontend loads at http://91.84.98.58
- [ ] API health responds
- [ ] Redis port 6379 closed to external access
- [ ] Backend port 8003 localhost only
- [ ] GPU available in worker container
- [ ] Video processing job completes
- [ ] Footage library (576 files) intact
- [ ] JWT_SECRET changed from leaked value
- [ ] API keys rotated after chat exposure