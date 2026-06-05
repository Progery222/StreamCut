import logging
from pathlib import Path

from config import settings

logger = logging.getLogger(__name__)


class StorageBackendError(Exception):
    """Raised when the storage backend itself is unavailable (network, credentials, bucket).

    Distinct from a missing key (which returns None from stream/download).
    """


class StorageFullError(Exception):
    """Raised when an upload fails because the storage backend is out of space/quota.

    Distinct from StorageBackendError so the pipeline can surface a user-facing
    "server is full" message instead of a generic error.
    """


# S3/MinIO error codes that mean "no room left".
_STORAGE_FULL_CODES = {"XMinioStorageFull", "InsufficientStorage", "QuotaExceeded"}
# Message fragments (lowercased) that mean the same. boto3's upload_file wraps the
# real error in S3UploadFailedError with NO `.response`, so the code is only in the text.
_STORAGE_FULL_MARKERS = (
    "minimum free drive threshold",
    "storage backend has reached",
    "no space left on device",
)


def _is_storage_full(exc: Exception) -> bool:
    resp = getattr(exc, "response", None)
    if isinstance(resp, dict):
        code = (resp.get("Error") or {}).get("Code", "")
        if code in _STORAGE_FULL_CODES:
            return True
    text = str(exc).lower()
    return any(marker in text for marker in _STORAGE_FULL_MARKERS)


class StorageService:
    """S3-compatible storage abstraction (MinIO / Cloudflare R2 / local fallback).

    Priority: MINIO_URL > R2 vars > local filesystem.
    """

    def __init__(self):
        self._s3_client = None

    @property
    def enabled(self) -> bool:
        return bool(self._endpoint and self._access_key and self._bucket)

    # ── S3 config resolution (MinIO takes priority over R2) ──────────────

    @property
    def _endpoint(self) -> str:
        return settings.minio_url or settings.r2_endpoint

    @property
    def _access_key(self) -> str:
        return settings.minio_access_key or settings.r2_access_key_id

    @property
    def _secret_key(self) -> str:
        return settings.minio_secret_key or settings.r2_secret_access_key

    @property
    def _bucket(self) -> str:
        return settings.minio_bucket or settings.r2_bucket

    @property
    def _public_url(self) -> str:
        return settings.minio_public_url or settings.r2_public_url or self._endpoint

    # ── S3 client ────────────────────────────────────────────────────────

    def _resolve_verify(self):
        if settings.minio_ca_bundle:
            return settings.minio_ca_bundle
        return settings.minio_tls_verify

    def _get_s3(self):
        if self._s3_client is None:
            import boto3
            from botocore.config import Config as BotoConfig

            verify_arg = self._resolve_verify()
            if verify_arg is False:
                import urllib3

                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

            self._s3_client = boto3.client(
                "s3",
                endpoint_url=self._endpoint,
                aws_access_key_id=self._access_key,
                aws_secret_access_key=self._secret_key,
                region_name="auto",
                config=BotoConfig(
                    signature_version="s3v4",
                    # Retry transient MinIO blips so a fully-rendered short isn't lost at upload,
                    # and don't starve the cut/render thread pool on the default 10-conn pool.
                    retries={"max_attempts": 5, "mode": "standard"},
                    max_pool_connections=20,
                ),
                verify=verify_arg,
            )
            self._ensure_bucket()
        return self._s3_client

    def _ensure_bucket(self):
        if settings.minio_skip_bucket_check:
            logger.warning("MINIO_SKIP_BUCKET_CHECK=true — skipping head_bucket()")
            return
        try:
            self._s3_client.head_bucket(Bucket=self._bucket)
            return
        except Exception as e:
            err = str(e)
        try:
            self._s3_client.create_bucket(Bucket=self._bucket)
            logger.info(f"Created bucket: {self._bucket}")
        except Exception as create_err:
            raise RuntimeError(
                f"MinIO bucket '{self._bucket}' inaccessible (head_bucket: {err}; "
                f"create_bucket: {create_err}). "
                f"Fix credentials/policy or set MINIO_SKIP_BUCKET_CHECK=true for emergency."
            ) from create_err

    # ── Upload ───────────────────────────────────────────────────────────

    def upload(self, local_path: Path, key: str, content_type: str = "video/mp4") -> str:
        if not self.enabled:
            return f"/storage/{key}"

        s3 = self._get_s3()
        try:
            s3.upload_file(
                str(local_path),
                self._bucket,
                key,
                ExtraArgs={"ContentType": content_type},
            )
        except Exception as e:
            if _is_storage_full(e):
                logger.error(f"Upload failed — storage full ({key}): {e}")
                raise StorageFullError(str(e)) from e
            raise
        url = f"{self._public_url}/{self._bucket}/{key}"
        logger.info(f"Uploaded: {key}")
        return url

    def upload_bytes(self, data: bytes, key: str, content_type: str = "application/json") -> str:
        if not self.enabled:
            return ""

        s3 = self._get_s3()
        try:
            s3.put_object(
                Bucket=self._bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
        except Exception as e:
            if _is_storage_full(e):
                logger.error(f"upload_bytes failed — storage full ({key}): {e}")
                raise StorageFullError(str(e)) from e
            raise
        return f"{self._public_url}/{self._bucket}/{key}"

    # ── Download ─────────────────────────────────────────────────────────

    def download(self, key: str, local_path: Path) -> bool:
        if not self.enabled:
            return False

        try:
            s3 = self._get_s3()
            local_path.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(self._bucket, key, str(local_path))
            return True
        except Exception as e:
            logger.debug(f"Download failed ({key}): {e}")
            return False

    def download_bytes(self, key: str) -> bytes | None:
        if not self.enabled:
            return None

        try:
            s3 = self._get_s3()
            resp = s3.get_object(Bucket=self._bucket, Key=key)
            return resp["Body"].read()
        except Exception:
            return None

    def stream(self, key: str) -> dict | None:
        """Return boto3 get_object response for streaming.

        Caller iterates `resp["Body"].iter_chunks(...)` and reads `resp["ContentLength"]`.
        Returns None when storage is disabled or the key is missing (NoSuchKey).
        Raises StorageBackendError on network/credentials/bucket failures
        (EndpointConnectionError, NoCredentialsError, etc. — these have no `.response`).
        """
        if not self.enabled:
            return None
        try:
            s3 = self._get_s3()
            return s3.get_object(Bucket=self._bucket, Key=key)
        except Exception as e:
            resp = getattr(e, "response", None)
            code = ""
            if isinstance(resp, dict):
                code = (resp.get("Error") or {}).get("Code", "")
            if code in {"NoSuchKey", "404", "NotFound"}:
                logger.debug(f"Stream miss ({key}): {e}")
                return None
            logger.warning(f"Stream backend error ({key}): {e}")
            raise StorageBackendError(str(e)) from e

    # ── Exists / Delete / List ───────────────────────────────────────────

    def exists(self, key: str) -> bool:
        if not self.enabled:
            return False

        try:
            s3 = self._get_s3()
            s3.head_object(Bucket=self._bucket, Key=key)
            return True
        except Exception:
            return False

    def delete(self, key: str) -> bool:
        if not self.enabled:
            return False

        try:
            s3 = self._get_s3()
            s3.delete_object(Bucket=self._bucket, Key=key)
            return True
        except Exception as e:
            logger.warning(f"Delete failed ({key}): {e}")
            return False

    def delete_prefix(self, prefix: str) -> int:
        if not self.enabled:
            return 0

        count = 0
        for key in self.list_keys(prefix):
            if self.delete(key):
                count += 1
        return count

    def list_keys(self, prefix: str) -> list[str]:
        if not self.enabled:
            return []

        try:
            s3 = self._get_s3()
            keys = []
            paginator = s3.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
                for obj in page.get("Contents", []):
                    keys.append(obj["Key"])
            return keys
        except Exception as e:
            logger.warning(f"List failed ({prefix}): {e}")
            return []

    def list_objects(self, prefix: str) -> list[dict]:
        """Like list_keys but returns {key, size, last_modified} per object (for retention)."""
        if not self.enabled:
            return []

        try:
            s3 = self._get_s3()
            objects = []
            paginator = s3.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
                for obj in page.get("Contents", []):
                    objects.append(
                        {
                            "key": obj["Key"],
                            "size": obj.get("Size", 0),
                            "last_modified": obj.get("LastModified"),
                        }
                    )
            return objects
        except Exception as e:
            logger.warning(f"List objects failed ({prefix}): {e}")
            return []

    # ── URL helpers ──────────────────────────────────────────────────────

    def get_url(self, key: str) -> str:
        if self.enabled:
            return f"{self._public_url}/{self._bucket}/{key}"
        return f"/storage/{key}"


storage = StorageService()
