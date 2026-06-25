import os
import subprocess
from pathlib import Path


def _container(service: str) -> str:
    """Resolve the running container name for a compose service.

    Robust to raw-compose, Coolify (``<svc>-<hash>``) and local-dev
    (``streamcut-worker-1``) naming by matching the compose-service label.
    """
    names = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}",
         "--filter", f"label=com.docker.compose.service={service}"],
        capture_output=True,
        text=True,
    ).stdout.split()
    if not names:
        raise SystemExit(f"No running container for compose service '{service}'")
    return names[0]


# Paths
BASE_DIR = Path("c:/Projects/StreamCut")
STORAGE_DIR = BASE_DIR / "storage"

# Folder with clean clips (original source)
SOURCE_SUBFOLDER = "dc0be4d8-a3ce-4af7-a6aa-f4e14fe5576d"
SOURCE_DIR = STORAGE_DIR / "processed" / SOURCE_SUBFOLDER

# Folder for watermarked clips (output)
TARGET_SUBFOLDER = "shorts-dc0be4d8"
PROCESSED_DIR = STORAGE_DIR / "processed" / TARGET_SUBFOLDER

LOGO_FILE = STORAGE_DIR / "rumble_logo.png"

# Watermark parameters
Y_POS = 910
BOX_X = 180
BOX_W = 720
BOX_H = 70

# Calculated for vertical center (assuming font size 40 and logo 48x48)
# Center line of box = 910 + 35 = 945
LOGO_X = 220
LOGO_Y = 921  # 945 - 24

TEXT_X = 278  # 220 (LOGO_X) + 48 (LOGO_W) + 10 (Padding)
TEXT_Y = 925  # 945 - 20 (half of 40 fontsize)
TEXT = "rumble.com/PhilGodlewski"


def create_placeholder_logo():
    if LOGO_FILE.exists():
        return
    print("Создаем временный логотип-заглушку...")
    subprocess.run(
        [
            "docker",
            "exec",
            _container("worker"),
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=#85C742:s=50x50:d=1",
            "-vframes",
            "1",
            "/app/storage/rumble_logo.png",
        ]
    )


def add_watermark_to_file(file_name: str):
    in_video_path = SOURCE_DIR / file_name
    out_video_path = PROCESSED_DIR / file_name  # Final destination

    # We use a temporary file inside the target folder to avoid any permission/overwrite issues during processing
    temp_out_file = PROCESSED_DIR / f"temp_{file_name}"

    print(f"Обработка {file_name}...")

    docker_in_video = f"/app/storage/processed/{SOURCE_SUBFOLDER}/{file_name}"
    docker_out_video = f"/app/storage/processed/{TARGET_SUBFOLDER}/{temp_out_file.name}"
    docker_logo = "/app/storage/rumble_logo.png"
    font = "/app/fonts/Montserrat-ExtraBold.ttf"

    vf = (
        f"drawbox=x={BOX_X}:y={Y_POS}:w={BOX_W}:h={BOX_H}:color=black@0.6:t=fill,"
        f"drawtext=fontfile='{font}':text='{TEXT}':fontsize=40:fontcolor=white:x={TEXT_X}:y={TEXT_Y}"
    )

    cmd = [
        "docker",
        "exec",
        _container("worker"),
        "ffmpeg",
        "-y",
        "-i",
        docker_in_video,
        "-i",
        docker_logo,
        "-filter_complex",
        f"[0:v]{vf}[with_text];[with_text][1:v]overlay=x={LOGO_X}:y={LOGO_Y}[out]",
        "-map",
        "[out]",
        "-map",
        "0:a?",
        "-c:a",
        "copy",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "23",
        docker_out_video,
    ]

    subprocess.run(cmd, capture_output=False)

    if temp_out_file.exists():
        if out_video_path.exists():
            os.remove(out_video_path)
        os.rename(temp_out_file, out_video_path)
        print(f"Успешно обработан: {file_name}")
    else:
        print(f"Ошибка при обработке {file_name}")


def main():
    if not SOURCE_DIR.exists():
        print(f"Папка с оригиналами {SOURCE_DIR} не найдена!")
        return

    if not PROCESSED_DIR.exists():
        os.makedirs(PROCESSED_DIR, exist_ok=True)

    files = [f for f in os.listdir(SOURCE_DIR) if f.endswith(".mp4")]
    print(f"Найдено {len(files)} оригиналов для обработки")

    for f in files:
        add_watermark_to_file(f)

    print("\nЗавершено!")


if __name__ == "__main__":
    main()
