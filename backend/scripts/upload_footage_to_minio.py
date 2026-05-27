"""Upload local footage_library/ to MinIO. Idempotent: skips already-present keys.

Usage:
    python -m scripts.upload_footage_to_minio
    python -m scripts.upload_footage_to_minio --source-dir /home/atom/footage_stage

Requires .env with MINIO_URL, MINIO_ACCESS_KEY, MINIO_SECRET_KEY, MINIO_BUCKET, MINIO_TLS_VERIFY.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

# Allow invocation as `python -m scripts.upload_footage_to_minio` from backend/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import settings  # noqa: E402
from services.storage import storage  # noqa: E402

logger = logging.getLogger("upload_footage")

MANIFEST_FILENAME = "library.json"
S3_PREFIX = "footage_library"
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".webm"}
PROGRESS_INTERVAL = 50


def upload_footage(source_dir: Path) -> tuple[int, int, int]:
    """Upload library.json + all video chunks. Returns (uploaded, skipped, failed)."""
    if not storage.enabled:
        raise RuntimeError("StorageService not enabled — check MINIO_URL/ACCESS_KEY/SECRET_KEY/BUCKET in .env")

    manifest = source_dir / MANIFEST_FILENAME
    if not manifest.exists():
        raise FileNotFoundError(
            f"Manifest not found: {manifest}. Run `python -m scripts.prepare_footage` first."
        )

    # Pre-flight + skip-set in one call: list_keys triggers _get_s3() → _ensure_bucket()
    # → RuntimeError on 403/404 unless MINIO_SKIP_BUCKET_CHECK=true. Reusing the result as
    # a set avoids ~700 HEAD round-trips per run vs storage.exists() per chunk.
    existing_keys = set(storage.list_keys(f"{S3_PREFIX}/"))

    logger.info(f"Uploading manifest {manifest.name} (overwrite)")
    storage.upload(manifest, f"{S3_PREFIX}/{MANIFEST_FILENAME}", content_type="application/json")

    uploaded, skipped, failed = 0, 0, 0

    chunks = sorted(p for p in source_dir.rglob("*") if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS)
    total = len(chunks)
    logger.info(f"Found {total} chunk file(s) under {source_dir}")

    for chunk in chunks:
        rel = chunk.relative_to(source_dir).as_posix()
        s3_key = f"{S3_PREFIX}/{rel}"

        if s3_key in existing_keys:
            skipped += 1
        else:
            try:
                storage.upload(chunk, s3_key)
                uploaded += 1
            except Exception as e:
                logger.error(f"FAILED {s3_key}: {e}")
                failed += 1

        done = uploaded + skipped + failed
        if done % PROGRESS_INTERVAL == 0:
            logger.info(f"progress: {done}/{total} (uploaded={uploaded} skipped={skipped} failed={failed})")

    return uploaded, skipped, failed


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--source-dir",
        type=Path,
        default=settings.footage_library_path,
        help=f"Local footage_library root (default: {settings.footage_library_path})",
    )
    args = ap.parse_args()

    if not args.source_dir.exists():
        logger.error(f"Source dir does not exist: {args.source_dir}")
        return 2

    try:
        uploaded, skipped, failed = upload_footage(args.source_dir)
    except (FileNotFoundError, RuntimeError) as e:
        logger.error(str(e))
        return 2

    logger.info(f"DONE: uploaded={uploaded} skipped={skipped} failed={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
