"""Read-only MinIO usage report for the StreamCut bucket.

Shows per-prefix object count, size, and age span so you can watch how full the
shared MinIO drive is getting (the `processed/` prefix is the one that grows).
Touches nothing — pure listing.

Usage (on the prod host). The backend container name varies (raw-compose vs
Coolify `<svc>-<hash>`), so resolve it by its compose-service label:
    docker exec "$(docker ps -q -f label=com.docker.compose.service=backend)" python -m scripts.minio_usage
    docker exec "$(docker ps -q -f label=com.docker.compose.service=backend)" python -m scripts.minio_usage --prefix processed/

Requires .env with MINIO_URL, MINIO_ACCESS_KEY, MINIO_SECRET_KEY, MINIO_BUCKET.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

# Allow invocation as `python -m scripts.minio_usage` from backend/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import settings  # noqa: E402
from services.storage import storage  # noqa: E402

GIB = 1024**3
# footage_library/ is intentional B-roll storage and is never pruned by retention.
DEFAULT_PREFIXES = ("processed/", "downloads/", "cache/", "footage_library/")


def _age_days(dt: datetime | None, now: datetime) -> float | None:
    return (now - dt).total_seconds() / 86400 if dt else None


def report(prefixes: tuple[str, ...]) -> None:
    if not storage.enabled:
        print("StorageService not enabled (no MINIO_URL/keys) — using LOCAL disk, no MinIO to report.")
        return

    now = datetime.now(UTC)
    print(f"MinIO bucket: {storage._bucket}  endpoint: {storage._endpoint}")
    print(f"{'prefix':<20}{'objects':>9}{'size (GiB)':>13}{'>7d (GiB)':>12}{'oldest (d)':>12}{'newest (d)':>12}")
    print("-" * 78)

    grand_size = 0
    grand_old = 0
    for prefix in prefixes:
        objs = storage.list_objects(prefix)
        size = sum(o.get("size", 0) for o in objs)
        stamps = [o["last_modified"] for o in objs if o.get("last_modified")]
        old = sum(o.get("size", 0) for o in objs if o.get("last_modified") and (now - o["last_modified"]).days >= 7)
        oldest = _age_days(min(stamps), now) if stamps else None  # earliest object = largest age
        newest = _age_days(max(stamps), now) if stamps else None  # latest object = smallest age
        grand_size += size
        grand_old += old
        print(
            f"{prefix:<20}{len(objs):>9}{size / GIB:>13.2f}{old / GIB:>12.2f}"
            f"{(oldest if oldest is not None else 0):>12.1f}{(newest if newest is not None else 0):>12.1f}"
        )

    print("-" * 78)
    print(f"{'TOTAL':<20}{'':>9}{grand_size / GIB:>13.2f}{grand_old / GIB:>12.2f}")
    cap = settings.processed_retention_max_total_gb
    print(
        f"\nRetention: enabled={settings.minio_retention_enabled} dry_run={settings.retention_dry_run} "
        f"| processed cap={cap} GiB, age>{settings.processed_retention_max_age_hours}h, runs every 6h."
    )
    print("Tip: '>7d (GiB)' is roughly what the next retention sweep can free from processed/.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only MinIO usage report.")
    parser.add_argument("--prefix", action="append", help="Limit to this prefix (repeatable). Default: all.")
    args = parser.parse_args()
    prefixes = tuple(args.prefix) if args.prefix else DEFAULT_PREFIXES
    report(prefixes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
