import asyncio
import os
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from backend.services.media_service import InvalidVideo, ProbeUnavailable, check_video

VIDEO = ("-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=10")
AUDIO = ("-f", "lavfi", "-i", "sine=duration=1")

MakeVideo = Callable[..., Path]


def check(path: Path, max_duration: float = 300, timeout: float = 10) -> float:
    return asyncio.run(
        check_video(path, max_duration_seconds=max_duration, timeout_seconds=timeout)
    )


def rejection_code(path: Path, **limits: float) -> str:
    with pytest.raises(InvalidVideo) as error:
        check(path, **limits)
    return error.value.code


def test_valid_video_returns_its_duration(valid_video: Path) -> None:
    assert check(valid_video) == pytest.approx(1, abs=0.1)


def test_video_that_is_too_long_is_rejected(valid_video: Path) -> None:
    assert rejection_code(valid_video, max_duration=0.5) == "video_too_long"


@pytest.mark.parametrize(
    "content",
    [
        b"just some text",
        b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"x" * 999,
    ],
    ids=["text", "fake header"],
)
def test_fake_mp4_is_rejected(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "fake.mp4"
    path.write_bytes(content)
    assert rejection_code(path) == "invalid_video"


@pytest.mark.parametrize("container", ["mov", "matroska"])
def test_other_containers_named_mp4_are_rejected(
    make_video: MakeVideo, container: str
) -> None:
    path = make_video(f"{container}.mp4", *VIDEO, *AUDIO, "-f", container)
    assert rejection_code(path) == "invalid_video"


def test_video_and_audio_tracks_are_required(make_video: MakeVideo) -> None:
    silent = make_video("silent.mp4", *VIDEO)
    audio_only = make_video("audio_only.mp4", *AUDIO)
    assert rejection_code(silent) == "missing_audio_track"
    assert rejection_code(audio_only) == "missing_video_track"


def test_known_muted_recording_still_requires_video(make_video: MakeVideo) -> None:
    silent = make_video("known-muted.mp4", *VIDEO)
    duration = asyncio.run(
        check_video(
            silent, max_duration_seconds=300, timeout_seconds=10, require_audio=False
        )
    )
    assert duration == pytest.approx(1, abs=0.1)


def test_cover_image_is_not_a_video_track(make_video: MakeVideo) -> None:
    path = make_video(
        "cover.mp4",
        *AUDIO,
        *("-f", "lavfi", "-i", "color=size=64x64:duration=0.04:rate=25"),
        *("-map", "0", "-map", "1", "-c:v", "mjpeg", "-pix_fmt", "yuvj420p"),
        *("-frames:v", "1", "-disposition:v:0", "attached_pic"),
    )
    assert rejection_code(path) == "missing_video_track"


def test_truncated_video_can_pass(valid_video: Path, tmp_path: Path) -> None:
    """Known limit: only decoding the whole video can find missing data."""
    path = tmp_path / "truncated.mp4"
    content = valid_video.read_bytes()
    path.write_bytes(content[: len(content) * 3 // 4])
    assert check(path) == pytest.approx(1, abs=0.1)


def test_slow_ffprobe_is_killed(
    valid_video: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid_file = tmp_path / "pid"
    fake = tmp_path / "ffprobe"
    fake.write_text(f'#!/bin/sh\necho $$ > "{pid_file}"\nexec sleep 30\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")

    start = time.monotonic()
    assert rejection_code(valid_video, timeout=1) == "video_check_timeout"
    assert time.monotonic() - start < 10
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


def test_missing_ffprobe_is_reported(
    valid_video: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ProbeUnavailable):
        check(valid_video)
