import asyncio
import subprocess


def test():
    # Create test video 1080x1920
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=gray:s=1080x1920:d=1", "temp_vid.mp4"])
    # Create test logo 60x60 green rect
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=green:s=60x60:d=1", "-frames:v", "1", "temp_logo.png"]
    )

    vf = (
        "drawbox=x=190:y=900:w=700:h=80:color=black@0.6:t=fill,"
        "drawtext=text='rumble.com/PhilGodlewski':fontsize=44:fontcolor=white:x=300:y=918"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        "temp_vid.mp4",
        "-i",
        "temp_logo.png",
        "-filter_complex",
        f"[0:v]{vf}[with_text];[with_text][1:v]overlay=x=220:y=910[out]",
        "-map",
        "[out]",
        "test_out.mp4",
    ]

    print("Running ffmpeg...")
    subprocess.run(cmd, capture_output=True)
    print("Done")


if __name__ == "__main__":
    test()
