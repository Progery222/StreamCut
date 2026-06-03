"""On-demand cleanup of shorts/cache from MinIO + local storage + Redis job state.

Runs INSIDE the backend container so it shares the same config and storage
abstraction as the live app. Safe by default — requires explicit confirmation
unless --yes is given. Supports dry-run.

Usage (from streamcut server, via the helper wrapper):
    ~/repos/streamcut/scripts/cleanup-shorts.sh --shorts --dry-run
    ~/repos/streamcut/scripts/cleanup-shorts.sh --shorts --yes
    ~/repos/streamcut/scripts/cleanup-shorts.sh --all --older-than 7 --yes

Or directly:
    docker exec -it streamcut-backend python -m scripts.cleanup_processed --shorts --dry-run

Targets (combinable; nothing is cleaned unless explicitly selected):
    --shorts      Delete processed/ prefix in MinIO + local storage/processed/
    --downloads   Delete downloads/ prefix in MinIO + local storage/downloads/
    --cache       Delete cache/ prefix in MinIO + local storage/cache/
    --redis-jobs  Delete all Redis job:*:state / :owner / :result keys
    --all         Shorthand for --shorts --downloads --cache --redis-jobs

Modifiers:
    --older-than N   Only delete files/objects older than N days (default: 0 = all)
    --dry-run        Print what would be deleted, don't delete
    --yes / -y       Skip the interactive confirmation prompt
"""

from __future__ import annotations

import argparse
import logging
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Allow invocation as `python -m scripts.cleanup_processed` from backend/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import redis as redis_lib  # noqa: E402
from config import settings  # noqa: E402
from services.storage import storage  # noqa: E402

logger = logging.getLogger("cleanup_processed")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

PREFIXES: dict[str, tuple[str, Path]] = {
    "shorts": ("processed/", settings.processed_path),
    "downloads": ("downloads/", settings.downloads_path),
    "cache": ("cache/", settings.cache_path),
}


def _confirm(prompt: str) -> bool:
    try:
        ans = input(prompt).strip().lower()
    except EOFError:
        return False
    return ans in {"yes", "y", "да", "д"}


def _age_cutoff_ts(older_than_days: int) -> float | None:
    if older_than_days <= 0:
        return None
    return (datetime.now(timezone.utc) - timedelta(days=older_than_days)).timestamp()


def cleanup_minio_prefix(prefix: str, cutoff_ts: float | None, dry_run: bool) -> tuple[int, int]:
    """Delete all objects under prefix. Returns (deleted, skipped_by_age)."""
    if not storage.enabled:
        logger.info(f"[minio] storage disabled, skipping {prefix}")
        return 0, 0

    keys = storage.list_keys(prefix)
    if not keys:
        logger.info(f"[minio] {prefix}: empty")
        return 0, 0

    s3 = storage._get_s3()
    bucket = storage._bucket
    deleted, kept = 0, 0

    for key in keys:
        if cutoff_ts is not None:
            try:
                head = s3.head_object(Bucket=bucket, Key=key)
                mtime = head["LastModified"].timestamp()
                if mtime > cutoff_ts:
                    kept += 1
                    continue
            except Exception as exc:
                logger.warning(f"[minio] head failed for {key}: {exc}")
                kept += 1
                continue

        if dry_run:
            logger.info(f"[minio][dry-run] would delete {key}")
            deleted += 1
        else:
            if storage.delete(key):
                deleted += 1
            else:
                kept += 1

    logger.info(f"[minio] {prefix}: deleted={deleted} kept={kept}")
    return deleted, kept


def cleanup_local_dir(local_dir: Path, cutoff_ts: float | None, dry_run: bool) -> tuple[int, int]:
    """Delete files under local_dir. Returns (deleted, kept)."""
    if not local_dir.exists():
        logger.info(f"[local] {local_dir}: does not exist")
        return 0, 0

    deleted, kept = 0, 0
    for entry in local_dir.iterdir():
        if cutoff_ts is not None:
            try:
                mtime = entry.stat().st_mtime
                if mtime > cutoff_ts:
                    kept += 1
                    continue
            except OSError:
                kept += 1
                continue

        if dry_run:
            logger.info(f"[local][dry-run] would remove {entry}")
            deleted += 1
            continue

        try:
            if entry.is_dir():
                shutil.rmtree(entry)
            else:
                entry.unlink()
            deleted += 1
        except Exception as exc:
            logger.warning(f"[local] remove failed for {entry}: {exc}")
            kept += 1

    logger.info(f"[local] {local_dir}: deleted={deleted} kept={kept}")
    return deleted, kept


def cleanup_redis_jobs(dry_run: bool) -> int:
    r = redis_lib.from_url(settings.redis_url)
    patterns = ("job:*:state", "job:*:owner", "job:*:result")
    total = 0
    for pattern in patterns:
        keys = list(r.scan_iter(pattern))
        if not keys:
            continue
        if dry_run:
            logger.info(f"[redis][dry-run] would delete {len(keys)} keys matching {pattern}")
        else:
            r.delete(*keys)
            logger.info(f"[redis] deleted {len(keys)} keys matching {pattern}")
        total += len(keys)
    return total


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--shorts", action="store_true", help="Delete processed/ (generated shorts)")
    parser.add_argument("--downloads", action="store_true", help="Delete downloads/ (cached source videos)")
    parser.add_argument("--cache", action="store_true", help="Delete cache/ (transcription cache)")
    parser.add_argument("--redis-jobs", action="store_true", help="Delete all Redis job:* keys")
    parser.add_argument("--all", action="store_true", help="Shorthand for --shorts --downloads --cache --redis-jobs")
    parser.add_argument("--older-than", type=int, default=0, metavar="DAYS",
                        help="Only delete entries older than this many days (default: 0 = all)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be deleted, do nothing")
    parser.add_argument("-y", "--yes", action="store_true", help="Skip confirmation prompt")
    args = parser.parse_args()

    if args.all:
        args.shorts = args.downloads = args.cache = args.redis_jobs = True

    targets = []
    if args.shorts:
        targets.append("shorts")
    if args.downloads:
        targets.append("downloads")
    if args.cache:
        targets.append("cache")
    if args.redis_jobs:
        targets.append("redis-jobs")

    if not targets:
        parser.error("nothing to do — select at least one of --shorts/--downloads/--cache/--redis-jobs/--all")

    age_descr = f"older than {args.older_than} days" if args.older_than > 0 else "ALL ages"
    mode = "DRY RUN" if args.dry_run else "DELETE"

    logger.info(f"Mode: {mode}")
    logger.info(f"Targets: {', '.join(targets)}")
    logger.info(f"Age filter: {age_descr}")

    if not args.dry_run and not args.yes:
        if not _confirm("Proceed? Type 'yes' to confirm: "):
            logger.info("Cancelled.")
            return 1

    cutoff_ts = _age_cutoff_ts(args.older_than)
    total_deleted = 0

    for target in ("shorts", "downloads", "cache"):
        if not getattr(args, target):
            continue
        prefix, local_dir = PREFIXES[target]
        m_del, _ = cleanup_minio_prefix(prefix, cutoff_ts, args.dry_run)
        l_del, _ = cleanup_local_dir(local_dir, cutoff_ts, args.dry_run)
        total_deleted += m_del + l_del

    if args.redis_jobs:
        total_deleted += cleanup_redis_jobs(args.dry_run)

    verb = "would delete" if args.dry_run else "deleted"
    logger.info(f"Done — total {verb}: {total_deleted}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
