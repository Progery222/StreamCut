<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-05-25 | Updated: 2026-05-25 -->

# scripts (repo root)

## Purpose
Shell scripts for operations that wrap the whole stack — currently only the production deployment script. Python operational tools live in `../backend/scripts/` instead.

## Key Files

| File | Description |
|------|-------------|
| `deploy.sh` | Production deploy — validates prerequisites, validates `.env`, creates storage subdirs, builds + starts the GPU/prod compose stack, waits on the `:8003/health` endpoint |

## `deploy.sh` Behavior

```bash
./scripts/deploy.sh             # full build + start
./scripts/deploy.sh --dry-run   # check prereqs and .env only, then exit
./scripts/deploy.sh --no-build  # start with existing images
```

Compose stack used: `docker-compose.yml + docker-compose.gpu.yml + docker-compose.prod.yml` (layered, in that order).

Pre-flight checks (all must pass):
- Docker Compose v2+ available
- `nvidia-smi` present (warn-only — script continues without GPU)
- `≥50 GB` free on `/`
- `≥8 GB` total RAM
- `.env` exists and contains a real `JWT_SECRET` (rejects `changeme`, `placeholder`, etc.)
- `.env` contains an `OPENAI_API_KEY` matching `sk-[a-zA-Z0-9_-]{20,}` and not containing `YOUR|PLACEHOLDER|EXAMPLE`

Health check polls `http://localhost:8003/health` every 2s for up to 120s.

## For AI Agents

### Working In This Directory
- This script is **bash + POSIX-only** — designed for Linux production hosts. Don't add PowerShell-isms or assume Windows tooling.
- It uses `set -euo pipefail` — any new command that's allowed to fail must explicitly `|| true`.
- The placeholder regex (`grep -qEi 'YOUR|PLACEHOLDER|EXAMPLE'`) is intentionally broad. If you add a real env var whose value legitimately contains one of those strings, exempt it explicitly instead of weakening the check.
- Adding a new required env var → add a `grep` validation block here AND document it in `../.env.example`.
- If you change the health port from `:8003`, mirror it in `../docker-compose.prod.yml` and `../nginx.conf`.

### Testing Requirements
- Test with `--dry-run` against a clean `.env.example`-derived file before merging changes to the validation logic.
- No CI runs this script. Manual smoke on a staging host is the bar.

## Dependencies

### Internal
- Reads `../.env`, `../docker-compose.yml`, `../docker-compose.gpu.yml`, `../docker-compose.prod.yml`.
- Creates `../storage/{downloads,processed,temp,cache,footage_library}`.

### External
- bash, docker (with Compose v2), curl, awk, df, free, grep, nvidia-smi (optional).

<!-- MANUAL: Add hand-written notes below this line; they survive regeneration. -->
