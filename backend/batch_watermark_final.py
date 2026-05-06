import os
import subprocess
import logging
from pathlib import Path

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("BATCH_BRANDING")

# Paths
# TARGET CORRECTED TO JOB ID FOLDER
INPUT_DIR = "/app/storage/processed/063d09ea-0be1-4803-9da8-40f4e7792a4d"
# We save locally within that folder to avoid path confusion
OUTPUT_DIR = "/app/storage/processed/063d09ea-0be1-4803-9da8-40f4e7792a4d/watermarked"
LOGO_PATH = "/app/storage/rumble_logo.png"

# Style Settings
LOGO_HEIGHT = 80
TEXT_SIZE = 44
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
LINK_TEXT = "rumble.com/PhilGodlewski"

# Coordinates Refined for "Screen 1" Look
COORD_X_LOGO = 200
COORD_Y_LOGO = 920
COORD_X_TEXT = 300
COORD_Y_TEXT = 938


def process_batch():
    # Ensure output dir exists
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # Get all mp4 files
    shorts = [f for f in os.listdir(INPUT_DIR) if f.endswith(".mp4") and f.startswith("short_")]
    shorts.sort(key=lambda x: int(x.split("_")[1]) if "_" in x and x.split("_")[1].isdigit() else 0)

    logger.info(f"Found {len(shorts)} shorts to process.")

    for filename in shorts:
        input_path = os.path.join(INPUT_DIR, filename)
        output_path = os.path.join(OUTPUT_DIR, filename)

        logger.info(f"Watermarking (Bold): {filename}")

        # Build filter complex
        filter_complex = (
            f"[1:v]scale=-1:{LOGO_HEIGHT}[logo]; "
            f"[0:v]drawbox=y=930:h=60:color=black@0.5:t=fill[bg]; "
            f"[bg][logo]overlay={COORD_X_LOGO}:{COORD_Y_LOGO}[v1]; "
            f"[v1]drawtext=text='{LINK_TEXT}':fontfile='{FONT_PATH}':fontsize={TEXT_SIZE}:"
            f"fontcolor=white:x={COORD_X_TEXT}:y={COORD_Y_TEXT}"
        )

        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            input_path,
            "-i",
            LOGO_PATH,
            "-filter_complex",
            filter_complex,
            "-c:a",
            "copy",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            output_path,
        ]

        try:
            subprocess.run(cmd, check=True, capture_output=True)
            logger.info(f"Success: {filename}")
        except subprocess.CalledProcessError as e:
            logger.error(f"Error processing {filename}: {e.stderr.decode()}")


if __name__ == "__main__":
    process_batch()
