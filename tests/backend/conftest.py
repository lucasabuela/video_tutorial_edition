"""Short test videos, generated with ffmpeg so that none is versioned."""

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

MakeVideo = Callable[..., Path]

VIDEO = ("-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=10")
AUDIO = ("-f", "lavfi", "-i", "sine=duration=1")


@pytest.fixture(scope="session")
def make_video(tmp_path_factory: pytest.TempPathFactory) -> MakeVideo:
    directory = tmp_path_factory.mktemp("videos")

    def make(name: str, *args: str) -> Path:
        path = directory / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", *args, str(path)], check=True)
        return path

    return make


@pytest.fixture(scope="session")
def valid_video(make_video: MakeVideo) -> Path:
    return make_video("valid.mp4", *VIDEO, *AUDIO, "-movflags", "+faststart")
