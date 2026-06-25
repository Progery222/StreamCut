import hashlib
import uuid

from celery import Celery

# 1. Config
REDIS_URL = "redis://redis:6379/0"
LOCAL_FILE_NAME = "5edf5e261308.mp4"  # Already in storage/downloads/
FAKE_URL = f"manual_reprocess_{LOCAL_FILE_NAME}"  # We will use this to skip download

# 2. Hash
url_hash = hashlib.md5(FAKE_URL.encode()).hexdigest()[:12]
print(f"Fake URL: {FAKE_URL}")
print(f"URL Hash: {url_hash}")

# 3. Setup Celery Connection (inside docker)
celery_app = Celery("videoshorts", broker=REDIS_URL, backend=REDIS_URL)

# 4. Preparing Job
job_id = str(uuid.uuid4())
options = {
    "language": "auto",
    "max_shorts": 50,
    "min_duration": 15,
    "max_duration": 60,
    "caption_style": "bold",  # User likes good visibility
    "reframe_mode": "center",
    "add_music": "none",
    "footage_layout": "footage_bottom",  # User requested footage bottom
    "footage_category": "random",  # Any category
    "caption_position": "auto",
    "username": "admin",
}

# 5. The script will be run via docker exec, so it has access to /app/storage
# We need to ensure /app/storage/downloads/<url_hash>.mp4 exists
import os
import shutil

src = f"/app/storage/downloads/{LOCAL_FILE_NAME}"
dst = f"/app/storage/downloads/{url_hash}.mp4"

if os.path.exists(src):
    print(f"Copying {src} to {dst} to satisfy cache...")
    shutil.copy2(src, dst)
else:
    print(f"Error: Source {src} not found!")
    exit(1)

# 6. Trigger
print(f"Triggering job {job_id} for URL {FAKE_URL}...")
celery_app.send_task("process_video", args=[job_id, FAKE_URL, options], task_id=job_id)
print(f"\nSUCCESS! Job ID: {job_id}")
print(
    f"Check progress in your dashboard or with: docker exec \"$(docker ps -q -f label=com.docker.compose.service=backend)\" python -c \"import redis; r=redis.from_url('{REDIS_URL}'); print(r.get('job:{job_id}:state'))\""
)
