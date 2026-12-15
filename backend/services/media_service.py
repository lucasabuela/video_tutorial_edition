"""Checks recordings with ffprobe."""

import asyncio
import json
import math
from pathlib import Path
from typing import Any


class InvalidVideo(Exception):
    """The file breaks a video rule. `code` is sent to the frontend."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ProbeUnavailable(Exception):
    """ffprobe could not be started."""


async def check_video(
    path: Path,
    *,
    max_duration_seconds: float,
    timeout_seconds: float,
    require_audio: bool = True,
) -> float:
    """Checks the container, tracks and duration, and returns the duration.

    ffprobe mostly reads metadata: a truncated file can pass. Finding missing
    data requires decoding the whole video.
    """
    output = await _run_ffprobe(path, timeout_seconds)
    try:
        return _check_metadata(json.loads(output), max_duration_seconds, require_audio)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise InvalidVideo("invalid_video") from error


async def _run_ffprobe(path: Path, timeout_seconds: float) -> bytes:
    # `resolve` reads the file system. The upload slot is already reserved, so
    # this `await` cannot let two uploads pass the limits together.
    absolute_path = await asyncio.to_thread(path.resolve)
    try:
        process = await asyncio.create_subprocess_exec(
            "ffprobe",
            *("-v", "error"),
            # The file is untrusted: only local files and the MP4/MOV demuxer.
            *("-protocol_whitelist", "file"),
            *("-f", "mov"),
            "-show_entries",
            "format=duration:format_tags=major_brand"
            ":stream=codec_type:stream_disposition=attached_pic",
            *("-of", "json"),
            str(absolute_path),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as error:
        raise ProbeUnavailable("ffprobe could not be started") from error

    try:
        async with asyncio.timeout(timeout_seconds):
            output, _ = await process.communicate()
    except TimeoutError as error:
        raise InvalidVideo("video_check_timeout") from error
    finally:
        # Also reached if the request is cancelled.
        if process.returncode is None:
            process.kill()
            await process.wait()

    if process.returncode != 0:
        raise InvalidVideo("invalid_video")
    return output


def _check_metadata(
    metadata: dict[str, Any], max_duration_seconds: float, require_audio: bool
) -> float:
    container = metadata["format"]
    # ffprobe gives MP4 and QuickTime (MOV) the same format name.
    brand = container.get("tags", {}).get("major_brand", "").strip()
    if not brand or brand == "qt":
        raise InvalidVideo("invalid_video")

    tracks = {
        stream.get("codec_type")
        for stream in metadata["streams"]
        # A cover image is listed as a video stream.
        if not stream.get("disposition", {}).get("attached_pic")
    }
    if "video" not in tracks:
        raise InvalidVideo("missing_video_track")
    if require_audio and "audio" not in tracks:
        raise InvalidVideo("missing_audio_track")

    duration = float(container["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise InvalidVideo("invalid_video")
    if duration > max_duration_seconds:
        raise InvalidVideo("video_too_long")
    return duration
