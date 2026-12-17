FROM python:3.11-slim

ARG STREAMCUT_BACKEND_CONTAINER_PORT=8000
ENV STREAMCUT_BACKEND_CONTAINER_PORT=${STREAMCUT_BACKEND_CONTAINER_PORT}

RUN apt-get update && apt-get install -y \
    ffmpeg \
    git \
    wget \
    && rm -rf /var/lib/apt/lists/*

# yt-dlp needs a JavaScript runtime to run YouTube's player JS (signature / nsig
# deobfuscation). Without one it silently falls back to the few clients that need no
# JS (android_vr, visionos) — YouTube retires those periodically and every download
# then dies with "HTTP Error 403: Forbidden" (happened 2026-08-22). deno is the
# runtime yt-dlp enables by default.
ARG DENO_VERSION=v2.9.5
RUN wget -q -O /tmp/deno.zip \
        "https://github.com/denoland/deno/releases/download/${DENO_VERSION}/deno-x86_64-unknown-linux-gnu.zip" \
    && python -c "import zipfile; zipfile.ZipFile('/tmp/deno.zip').extractall('/usr/local/bin')" \
    && chmod +x /usr/local/bin/deno \
    && rm /tmp/deno.zip \
    && deno --version

WORKDIR /app

COPY requirements.txt ./
# When built from repo root context, backend/requirements.txt may exist
RUN if [ -f backend/requirements.txt ]; then cp backend/requirements.txt requirements.txt; fi
RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir \
        "openai>=1.60.0" \
        "httpx>=0.28.0" \
        "ultralytics>=8.3.0" \
        "absl-py" \
        "attrs>=19.1.0" \
        "flatbuffers>=2.0" \
        "matplotlib" \
        "opencv-contrib-python" \
        "protobuf>=4.25.3,<5" \
        "sounddevice>=0.4.4" \
        "python-jose[cryptography]==3.3.0" \
        "passlib[bcrypt]==1.7.4" \
        "bcrypt==4.1.3" \
        "google-api-python-client==2.131.0" \
        "google-auth-oauthlib==1.2.0" \
        "google-auth-httplib2==0.2.0" \
        "cryptography==42.0.8" \
        "google-genai>=1.0.0" \
        "boto3>=1.34.0" \
    && pip install --no-cache-dir --no-deps "mediapipe==0.10.15"

COPY . .

# When Railway builds with repo root as context, main.py ends up in backend/
RUN if [ -f backend/main.py ]; then cp -r backend/* . ; fi

# Always ship the newest yt-dlp: the pin in requirements.txt only sets a floor, and a
# months-old extractor is the single most common cause of download failures.
RUN pip install --no-cache-dir --upgrade yt-dlp

# Download YOLO model during build
RUN python -c "from ultralytics import YOLO; YOLO('yolov8n.pt')"

RUN mkdir -p /app/storage/downloads /app/storage/processed /app/storage/temp

EXPOSE ${STREAMCUT_BACKEND_CONTAINER_PORT}

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${STREAMCUT_BACKEND_CONTAINER_PORT:-8000}"]
