# Runbook: On-Demand Cleanup of Shorts / Caches / Job State

**What it does**: Wipes generated shorts, cached source videos, transcription cache, or Redis job state — on demand. Built for the operator who wants to "clear the deck" without waiting for the 7-day automatic cleanup.

**Where the script lives**:
- Python core: `backend/scripts/cleanup_processed.py` (inside the backend container)
- Shell wrapper: `scripts/cleanup-shorts.sh` (on the server, runs the Python inside `streamcut-backend`)

**Target server**: `atom@10.20.87.230` (the streamcut prod host).

---

## What this cleans (and what it does NOT)

| Flag | MinIO prefix | Local directory | Redis |
|---|---|---|---|
| `--shorts` | `processed/` | `STORAGE_PATH/processed/` | — |
| `--downloads` | `downloads/` | `STORAGE_PATH/downloads/` | — |
| `--cache` | `cache/` | `STORAGE_PATH/cache/` | — |
| `--redis-jobs` | — | — | All `job:*:state`, `job:*:owner`, `job:*:result` keys |
| `--all` | all three above | all three above | yes |

**Not touched (intentional):**
- MinIO `footage_library/` — B-roll library, expensive to rebuild
- The `temp/` working directory (handled by the existing scheduled `cleanup_files` task)
- `local_batch:slot:*` semaphore keys
- User accounts (`user:*` in Redis)

If you need to clear `footage_library` or `user:*`, do it manually — `cleanup-shorts.sh` deliberately refuses to.

---

## How to run it — quick recipes

All commands run on the streamcut server. SSH first:

```bash
ssh atom@10.20.87.230
cd ~/repos/streamcut
```

### See what would be deleted (always do this first)
```bash
./scripts/cleanup-shorts.sh --shorts --dry-run
```

### Wipe all generated shorts (most common case)
```bash
./scripts/cleanup-shorts.sh --shorts --yes
```

### Wipe everything older than 7 days
```bash
./scripts/cleanup-shorts.sh --all --older-than 7 --yes
```

### Wipe everything — shorts, downloads, cache, Redis jobs (nuclear)
```bash
./scripts/cleanup-shorts.sh --all --yes
```

### Interactive mode (asks for confirmation)
```bash
./scripts/cleanup-shorts.sh --shorts
# Proceed? Type 'yes' to confirm:
```

---

## Flags reference

```
--shorts          delete processed/ in MinIO + local mirror
--downloads       delete downloads/ in MinIO + local mirror
--cache           delete cache/ in MinIO + local mirror
--redis-jobs      delete all Redis job:*:state / :owner / :result keys
--all             shorthand for --shorts --downloads --cache --redis-jobs

--older-than N    only delete entries older than N days (default: 0 = all)
--dry-run         show what would be deleted, do nothing
-y, --yes         skip the interactive confirmation prompt
```

Combine freely — `./cleanup-shorts.sh --shorts --cache --older-than 3 --yes` deletes shorts and transcription cache older than 3 days, no prompt.

---

## Verification

### Before
```bash
docker exec streamcut-backend python -c "from services.storage import storage; k=storage.list_keys('processed/'); print('Files:', len(k))"
```

### After
Same command — count should drop to 0 (or to whatever the `--older-than` filter left).

You can also check Redis:
```bash
docker exec streamcut-redis redis-cli --scan --pattern 'job:*:state' | wc -l
```

---

## Safety

The script refuses to act unless you pass at least one target flag. There is no implicit "delete everything" — `--all` is explicit.

`--dry-run` does no I/O writes anywhere. Always use it first when in doubt.

Without `--yes`, the script prompts `Proceed? Type 'yes' to confirm:` and aborts on anything else (including Ctrl+C, EOF, empty input).

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `container 'streamcut-backend' is not running` | Stack down | `docker compose up -d` in `~/repos/streamcut` |
| `nothing to do — select at least one of --shorts...` | No target flag | Add `--shorts` / `--downloads` / etc. |
| `[minio] storage disabled` lines in output | `MINIO_URL` empty/missing in `.env` | Storage is in local-only mode — only local dirs are cleaned, which is correct |
| Redis cleanup deletes 0 keys but state existed | Keys already TTL'd (job_state_ttl_seconds default = 7d) | Not a bug — TTL expired naturally |
| Script hangs at confirmation | stdin is not a TTY (e.g. cron, CI) | Pass `--yes` |

---

## Operator scenarios

### "Throw away all shorts from a failed batch run"
```bash
./scripts/cleanup-shorts.sh --shorts --redis-jobs --yes
```
This deletes the shorts AND the Redis state, so re-running the batch starts fresh.

### "Free up disk on the server quickly"
```bash
./scripts/cleanup-shorts.sh --downloads --cache --yes
```
Downloads and cache are the largest disk consumers; processed shorts are usually in MinIO not on local disk.

### "Reset everything before a clean demo"
```bash
./scripts/cleanup-shorts.sh --all --yes
# Optional: restart the backend so any in-memory state goes too
docker compose restart backend worker
```

### "Conservative weekly cleanup"
```bash
./scripts/cleanup-shorts.sh --all --older-than 7 --yes
```
Keeps the last week of everything, nukes anything older.

---

## Out of scope

- **Scheduled cleanup**: the existing `cleanup_files` Celery beat task already runs hourly and clears LOCAL working files older than `FILE_MAX_AGE_HOURS` (default 168h = 7 days). It deliberately does NOT touch MinIO — see commit `64df644`. This runbook covers the manual MinIO cleanup gap.
- **Per-job cleanup**: use the existing `DELETE /jobs/{job_id}` HTTP endpoint for single-job removal — it correctly resolves `output_folder_name` from Redis state.
- **Bucket-side retention rules**: long-term, configure MinIO lifecycle rules so old shorts are auto-removed at the storage layer. That work is tracked separately.
