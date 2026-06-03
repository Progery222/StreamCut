"""One-shot download of all shorts from MinIO via SSH-tunneled S3 endpoint.

Requires SSH tunnel running:
  ssh -N -L 9000:10.25.172.208:9000 atom@10.20.87.230
"""

from __future__ import annotations

import os
import sys
import urllib3
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

import boto3
from botocore.config import Config
from tqdm import tqdm

# Suppress TLS warnings for self-signed cert
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

ENDPOINT = os.getenv("MINIO_ENDPOINT", "https://localhost:9000")
ACCESS_KEY = os.getenv("MINIO_ACCESS_KEY")
SECRET_KEY = os.getenv("MINIO_SECRET_KEY")
BUCKET = os.getenv("MINIO_BUCKET", "atome-videos")
PREFIX = os.getenv("MINIO_PREFIX", "processed/")
DEST = Path(os.getenv("DOWNLOAD_DEST", r"E:\StreamCut-shorts"))
PARALLEL = int(os.getenv("DOWNLOAD_PARALLEL", "8"))

if not ACCESS_KEY or not SECRET_KEY:
    sys.exit(
        "ERROR: set MINIO_ACCESS_KEY and MINIO_SECRET_KEY env vars before running. "
        "See docs/deploy/download-shorts-from-minio-runbook.md."
    )

# Windows-invalid characters that need to be replaced in filenames
INVALID_CHARS = '<>:"|?*'


def safe_path(key: str) -> Path:
    """Convert S3 key into a Windows-safe local path."""
    # Drop the "processed/" prefix
    rel = key[len(PREFIX):] if key.startswith(PREFIX) else key
    # Replace forbidden chars segment-by-segment (keep `/` as path separator)
    parts = []
    for seg in rel.split("/"):
        for ch in INVALID_CHARS:
            seg = seg.replace(ch, "_")
        parts.append(seg)
    return DEST.joinpath(*parts)


def main() -> int:
    s3 = boto3.client(
        "s3",
        endpoint_url=ENDPOINT,
        aws_access_key_id=ACCESS_KEY,
        aws_secret_access_key=SECRET_KEY,
        verify=False,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )

    print(f"Listing all objects under s3://{BUCKET}/{PREFIX} ...")
    paginator = s3.get_paginator("list_objects_v2")
    objects: list[tuple[str, int]] = []
    for page in paginator.paginate(Bucket=BUCKET, Prefix=PREFIX):
        for obj in page.get("Contents", []) or []:
            objects.append((obj["Key"], obj["Size"]))

    total_bytes = sum(size for _, size in objects)
    print(f"Found {len(objects)} files, total {total_bytes / 1024**3:.2f} GB")

    if not objects:
        print("Nothing to download.")
        return 0

    DEST.mkdir(parents=True, exist_ok=True)

    def download_one(key: str, size: int) -> tuple[str, bool, str]:
        local = safe_path(key)
        if local.exists() and local.stat().st_size == size:
            return key, True, "skip"
        local.parent.mkdir(parents=True, exist_ok=True)
        tmp = local.with_suffix(local.suffix + ".partial")
        try:
            s3.download_file(BUCKET, key, str(tmp))
            tmp.replace(local)
            return key, True, "ok"
        except Exception as e:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
            return key, False, str(e)[:200]

    skipped = 0
    downloaded = 0
    errors: list[tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=PARALLEL) as ex:
        futures = [ex.submit(download_one, k, s) for k, s in objects]
        with tqdm(total=len(objects), unit="file", desc="Downloading") as pbar:
            for fut in as_completed(futures):
                key, ok, status = fut.result()
                if not ok:
                    errors.append((key, status))
                elif status == "skip":
                    skipped += 1
                else:
                    downloaded += 1
                pbar.update(1)
                pbar.set_postfix(downloaded=downloaded, skipped=skipped, errors=len(errors))

    print(f"\nDone. Downloaded={downloaded} Skipped={skipped} Errors={len(errors)}")
    if errors:
        print("\nFirst 10 errors:")
        for key, err in errors[:10]:
            print(f"  {key}: {err}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
