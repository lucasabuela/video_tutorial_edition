"""Run the agent on a POC recording, standing in for the worker.

Prepares the agent's inputs with ffmpeg and the POC's Whisper transcript, calls `propose_scenario`
with the Aristote API, then writes `scenario.json` and `history.json` into
`data/runs/<recording name>/<date and time>/` (not versioned). The key is read from ARISTOTE_API_KEY
in the .env file at the repository root.

Usage: uv run python scripts/try_agent.py [recording dir] [context]
"""

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # to import `agent` when run as a script

from openai import OpenAI  # noqa: E402

from agent.contract import AgentError, AgentInputs, Segment  # noqa: E402
from agent.runtime import propose_scenario  # noqa: E402

DEFAULT_DIR = ROOT / "POC/videos/YTDown.com_YouTube_Media_6YfZ_gcmdtE_Tutoriel-Regressi-Fonctions-basiques_001_720p"
SCHEMA = json.loads((ROOT / "tests/fixtures/draft_scenario_schema.json").read_text())
SCENE_THRESHOLD = 0.01  # ffmpeg scene score (0-1); 0.01 gives 27 changes on the POC video, 0.05 only 7


def duration(video: Path) -> float:
    command = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)]
    return float(subprocess.run(command, capture_output=True, text=True, check=True).stdout)


def screen_changes(video: Path) -> list[float]:
    """Times at which ffmpeg's scene score exceeds the threshold."""
    command = ["ffmpeg", "-i", str(video), "-vf", f"select='gt(scene,{SCENE_THRESHOLD})',showinfo", "-f", "null", "-"]
    log = subprocess.run(command, capture_output=True, text=True, check=True).stderr
    return [float(match) for match in re.findall(r"pts_time:([\d.]+)", log)]


def whisper_segments(transcript: Path) -> list[Segment]:
    """Convert a whisper.cpp JSON transcript."""
    entries = json.loads(transcript.read_text())["transcription"]
    return [Segment(e["offsets"]["from"] / 1000, e["offsets"]["to"] / 1000, e["text"].strip()) for e in entries]


class FfmpegFrames:
    def __init__(self, video: Path):
        self.video = video
        # The audio can outlast the video, and ffmpeg returns no frame past the last one.
        command = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
                   "-of", "csv=p=0", str(video)]
        output = subprocess.run(command, capture_output=True, text=True, check=True).stdout
        self.last_frame = max(float(time) for time in output.split() if time != "N/A")

    def get_frame(self, time: float) -> bytes:
        print(f"  get_frame({time})")
        time = min(time, self.last_frame)  # past the last frame, it stays on screen
        command = ["ffmpeg", "-v", "error", "-ss", str(time), "-i", str(self.video), "-frames:v", "1",
                   "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "3", "-"]
        return subprocess.run(command, capture_output=True, check=True).stdout


def make_validate(total: float):
    """Stands in for the worker's check of the draft format."""

    def validate(scenario: dict) -> list[str]:
        errors = [f"missing field `{key}`" for key in SCHEMA["required"] if key not in scenario]
        if errors:
            return errors
        if not scenario["steps"]:
            errors.append("there is no step")
        for index, step in enumerate(scenario["steps"], start=1):
            missing = [key for key in ("start", "end", "title", "text", "evidence") if key not in step]
            if missing or not isinstance(step["evidence"], dict) or {"segments", "frames"} - step["evidence"].keys():
                errors.append(f"step {index} lacks fields: {missing or 'evidence.segments / evidence.frames'}")
            elif not 0 <= step["start"] < step["end"] <= total:
                errors.append(f"step {index}: the interval must satisfy 0 <= start < end <= {total}")
        for index, speedup in enumerate(scenario["speedups"], start=1):
            if not {"start", "end", "factor"} <= speedup.keys() or speedup["factor"] <= 1:
                errors.append(f"speed-up {index} needs start, end and a factor greater than 1")
        return errors

    return validate


def api_key() -> str:
    for line in (ROOT / ".env").read_text().splitlines():
        name, _, value = line.partition("=")
        if name.strip() == "ARISTOTE_API_KEY" and value.strip():
            return value.strip()
    return os.environ["ARISTOTE_API_KEY"]


def main() -> None:
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] else DEFAULT_DIR
    context = sys.argv[2] if len(sys.argv) > 2 else ""
    video = directory / "source.mp4"

    total = duration(video)
    changes = screen_changes(video)
    segments = whisper_segments(directory / "transcript.json")
    print(f"{total:.1f} s, {len(segments)} segments, {len(changes)} screen changes")

    client = OpenAI(base_url="https://llm.aristote.education/v1", api_key=api_key())
    inputs = AgentInputs(duration=total, segments=segments, screen_changes=changes, context=context)
    started = time.monotonic()
    output = ROOT / "data" / "runs" / directory.name / datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
    output.mkdir(parents=True)
    try:
        result = propose_scenario(inputs, FfmpegFrames(video), SCHEMA, make_validate(total), client)
    except AgentError as error:
        (output / "history.json").write_text(json.dumps(error.messages, ensure_ascii=False, indent=2))
        sys.exit(f"Failed after {time.monotonic() - started:.0f} s: {error}")

    (output / "scenario.json").write_text(json.dumps(result.scenario, ensure_ascii=False, indent=2))
    (output / "history.json").write_text(json.dumps(result.messages, ensure_ascii=False, indent=2))
    calls = sum(message["role"] == "assistant" for message in result.messages)
    print(f"Done in {time.monotonic() - started:.0f} s, {calls} model calls. Written to {output}/")
    print(json.dumps(result.scenario, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
