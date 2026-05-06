import subprocess

INPUT_PATH = "/app/storage/processed/shorts-dc0be4d8/short_1_from-struggles-to-millionaire.mp4"
OUTPUT_PATH = "/app/storage/test_bold.mp4"
LOGO_PATH = "/app/storage/rumble_logo.png"
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

filter_complex = (
    f"[1:v]scale=-1:80[logo]; "
    f"[0:v]drawbox=y=930:h=60:color=black@0.5:t=fill[bg]; "
    f"[bg][logo]overlay=200:920[v1]; "
    f"[v1]drawtext=text='rumble.com/PhilGodlewski':fontfile='{FONT_PATH}':fontsize=44:"
    f"fontcolor=white:x=300:y=938"
)

cmd = [
    "ffmpeg",
    "-y",
    "-i",
    INPUT_PATH,
    "-i",
    LOGO_PATH,
    "-filter_complex",
    filter_complex,
    "-frames:v",
    "60",  # just process 1 sec for test
    OUTPUT_PATH,
]

subprocess.run(cmd, check=True)
