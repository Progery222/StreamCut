import asyncio
import logging
from pathlib import Path

from utils.helpers import communicate_with_timeout as _communicate
from utils.helpers import ffmpeg_video_codec_args

from services.gpu_gate import encode_gate

logger = logging.getLogger(__name__)


class VideoCutter:
    def __init__(self, temp_dir: Path, output_dir: Path, gpu_holder: str = ""):
        self.temp_dir = temp_dir
        self.output_dir = output_dir
        self._gpu_holder = gpu_holder

    async def cut_clip(
        self,
        source: Path,
        start: float,
        end: float,
        output_path: Path,
    ) -> Path:
        duration = end - start

        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            str(start),
            "-i",
            str(source),
            "-t",
            str(duration),
            *ffmpeg_video_codec_args(crf=23, preset="fast"),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-avoid_negative_ts",
            "make_zero",
            str(output_path),
        ]

        async with encode_gate(self._gpu_holder):
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await _communicate(proc, "ffmpeg")

        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg ошибка: {stderr.decode()}")

        return output_path

    @staticmethod
    def _center_vertical_vf(width: int, height: int) -> str:
        """9:16 filter for the default center path: pad if the source is already portrait,
        else center-crop to 9:16, then scale to 1080x1920."""
        if height > width:
            return "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black"
        target_w = int(height * 9 / 16)
        x_offset = max(0, (width - target_w) // 2)
        return f"crop={target_w}:{height}:{x_offset}:0,scale=1080:1920"

    async def convert_to_vertical(
        self,
        source: Path,
        output_path: Path,
    ) -> Path:
        width, height = await self._get_video_dimensions(source)
        vf = self._center_vertical_vf(width, height)

        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(source),
            "-vf",
            vf,
            *ffmpeg_video_codec_args(crf=23, preset="fast"),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            str(output_path),
        ]

        async with encode_gate(self._gpu_holder):
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await _communicate(proc, "ffmpeg")

        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg ошибка при конвертации: {stderr.decode()}")

        return output_path

    async def cut_and_convert_to_vertical(
        self,
        source: Path,
        start: float,
        end: float,
        output_path: Path,
    ) -> Path:
        """Cut the segment AND apply the center 9:16 filter in ONE ffmpeg encode.

        Saves a full re-encode vs cut_clip() -> convert_to_vertical(). Frame accuracy is
        identical (input seeking + re-encode, same as cut_clip). Center path only — reframer
        and footage paths still cut first because they analyse/composite the intermediate clip.
        """
        width, height = await self._get_video_dimensions(source)
        vf = self._center_vertical_vf(width, height)
        duration = end - start

        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            str(start),
            "-i",
            str(source),
            "-t",
            str(duration),
            "-vf",
            vf,
            *ffmpeg_video_codec_args(crf=23, preset="fast"),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-avoid_negative_ts",
            "make_zero",
            str(output_path),
        ]

        async with encode_gate(self._gpu_holder):
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await _communicate(proc, "ffmpeg")

        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg ошибка (cut+vertical): {stderr.decode()}")

        return output_path

    async def convert_to_vertical_fit(
        self,
        source: Path,
        output_path: Path,
    ) -> Path:
        """Talking head: масштабируем видео в 9:16 с размытым фоном (без кропа)."""
        filter_complex = (
            "[0:v]split=2[bg][fg];"
            "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,gblur=sigma=30[blurred];"
            "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[scaled];"
            "[blurred][scaled]overlay=(W-w)/2:(H-h)/2[out]"
        )

        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(source),
            "-filter_complex",
            filter_complex,
            "-map",
            "[out]",
            "-map",
            "0:a?",
            *ffmpeg_video_codec_args(crf=23, preset="fast"),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            str(output_path),
        ]

        async with encode_gate(self._gpu_holder):
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await _communicate(proc, "ffmpeg")

        if proc.returncode != 0:
            logger.warning(f"Fit failed, fallback: {stderr.decode()[:200]}")
            return await self.convert_to_vertical(source, output_path)

        return output_path

    async def convert_to_vertical_smart(
        self,
        source: Path,
        output_path: Path,
        crop_filter: str,
    ) -> Path:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(source),
            "-vf",
            crop_filter,
            *ffmpeg_video_codec_args(crf=23, preset="fast"),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            str(output_path),
        ]

        async with encode_gate(self._gpu_holder):
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await _communicate(proc, "ffmpeg")

        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg ошибка при AI рефрейминге: {stderr.decode()}")

        return output_path

    async def _get_video_dimensions(self, path: Path) -> tuple[int, int]:
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0",
            str(path),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await _communicate(proc, "ffprobe")
        parts = stdout.decode().strip().split(",")
        return int(parts[0]), int(parts[1])

    async def _get_video_duration(self, path: Path) -> float:
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await _communicate(proc, "ffprobe")
        return float(stdout.decode().strip())

    async def convert_to_vertical_with_footage(
        self,
        source: Path,
        output_path: Path,
        layout: str,
        footage: Path,
    ) -> Path:
        """Composite a streamer clip with a single footage clip in one of three strict layouts.

        Canvas is always 1080x1920. Streamer and footage both fill their slots via
        increase+crop — no letterbox, no padding.

        Layouts:
            background:     full-screen footage + 1080x640 streamer overlaid at y=640
                            (streamer occupies exactly 1/3 of the canvas height)
            footage_top:    1080x960 footage on top + 1080x960 streamer on bottom (50/50)
            footage_bottom: 1080x960 streamer on top + 1080x960 footage on bottom (50/50)
        """
        clip_dur = await self._get_video_duration(source)

        if layout == "background":
            filter_complex = self._filter_background_third(clip_dur)
        elif layout == "footage_top":
            filter_complex = self._filter_footage_top_half(clip_dur)
        elif layout == "footage_bottom":
            filter_complex = self._filter_footage_bottom_half(clip_dur)
        else:
            raise ValueError(f"Unknown footage layout: {layout!r}")

        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(source),
            "-stream_loop",
            "-1",
            "-i",
            str(footage),
            "-filter_complex",
            filter_complex,
            "-map",
            "[out]",
            "-map",
            "0:a?",
            *ffmpeg_video_codec_args(crf=23, preset="fast"),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            str(output_path),
        ]

        logger.info(f"Footage composite: layout={layout} dur={clip_dur:.1f}s footage={footage.name}")
        async with encode_gate(self._gpu_holder):
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await _communicate(proc, "ffmpeg")

        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg ошибка при сборке с футажем (layout={layout}): {stderr.decode()[-400:]}")

        return output_path

    @staticmethod
    def _filter_footage_top_half(clip_dur: float) -> str:
        """50/50 split: footage on top (1080x960), streamer on bottom (1080x960)."""
        return (
            f"[1:v]scale=1080:960:force_original_aspect_ratio=increase,"
            f"crop=1080:960,trim=duration={clip_dur},setpts=PTS-STARTPTS[topband];"
            f"[0:v]scale=1080:960:force_original_aspect_ratio=increase,"
            f"crop=1080:960[mid];"
            f"[topband][mid]vstack=inputs=2[out]"
        )

    @staticmethod
    def _filter_footage_bottom_half(clip_dur: float) -> str:
        """50/50 split: streamer on top (1080x960), footage on bottom (1080x960)."""
        return (
            f"[1:v]scale=1080:960:force_original_aspect_ratio=increase,"
            f"crop=1080:960,trim=duration={clip_dur},setpts=PTS-STARTPTS[botband];"
            f"[0:v]scale=1080:960:force_original_aspect_ratio=increase,"
            f"crop=1080:960[mid];"
            f"[mid][botband]vstack=inputs=2[out]"
        )

    @staticmethod
    def _filter_background_third(clip_dur: float) -> str:
        """Full-screen footage with streamer overlaid as 1080x640 (1/3 height) at y=640."""
        return (
            f"[1:v]scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop=1080:1920,trim=duration={clip_dur},setpts=PTS-STARTPTS[bg];"
            f"[0:v]scale=1080:640:force_original_aspect_ratio=increase,"
            f"crop=1080:640[fg];"
            f"[bg][fg]overlay=0:640[out]"
        )
