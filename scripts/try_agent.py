"""Run the agent on a POC recording, standing in for the worker.

Prepares the agent's inputs with ffmpeg and the POC's Whisper transcript, calls
`propose_scenario` with the Aristote API, then writes `scenario.json` and
`history.json` into `data/runs/<recording name>/<date and time>/` (not versioned).
The key is read from ARISTOTE_API_KEY in the .env file at the repository root.

Usage: uv run python scripts/try_agent.py [recording dir] [context]
"""

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # to import `agent` when run as a script

from openai import OpenAI  # noqa: E402

from agent.contract import AgentError, AgentInputs, Segment  # noqa: E402
from agent.runtime import is_number, propose_scenario  # noqa: E402

DEFAULT_DIR = (
    ROOT
    / "POC/videos"
    / (
        "YTDown.com_YouTube_Media_6YfZ_gcmdtE_"
        "Tutoriel-Regressi-Fonctions-basiques_001_720p"
    )
)
SCHEMA = json.loads((ROOT / "tests/fixtures/draft_scenario_schema.json").read_text())
# ffmpeg scene score (0-1); 0.01 gives 27 changes on the POC video, 0.05 only 7.
SCENE_THRESHOLD = 0.01


def duration(video: Path) -> float:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "csv=p=0",
        str(video),
    ]
    return float(
        subprocess.run(command, capture_output=True, text=True, check=True).stdout
    )


def screen_changes(video: Path) -> list[float]:
    """Times at which ffmpeg's scene score exceeds the threshold."""
    command = [
        "ffmpeg",
        "-i",
        str(video),
        "-vf",
        f"select='gt(scene,{SCENE_THRESHOLD})',showinfo",
        "-f",
        "null",
        "-",
    ]
    log = subprocess.run(command, capture_output=True, text=True, check=True).stderr
    return [float(match) for match in re.findall(r"pts_time:([\d.]+)", log)]


def whisper_segments(transcript: Path) -> list[Segment]:
    """Convert a whisper.cpp JSON transcript."""
    entries = json.loads(transcript.read_text())["transcription"]
    return [
        Segment(
            e["offsets"]["from"] / 1000, e["offsets"]["to"] / 1000, e["text"].strip()
        )
        for e in entries
    ]


class FfmpegFrames:
    def __init__(self, video: Path):
        self.video = video
        # The audio can outlast the video; ffmpeg returns no frame past the last one.
        command = [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "packet=pts_time",
            "-of",
            "csv=p=0",
            str(video),
        ]
        output = subprocess.run(
            command, capture_output=True, text=True, check=True
        ).stdout
        # Packet times are absolute, whereas `-ss` counts from the file's start time.
        command = [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=start_time",
            "-of",
            "csv=p=0",
            str(video),
        ]
        start = float(
            subprocess.run(command, capture_output=True, text=True, check=True).stdout
        )
        self.last_frame = (
            max(float(time) for time in output.split() if time != "N/A") - start
        )

    def get_frame(self, time: float) -> bytes:
        print(f"  get_frame({time})")
        time = min(time, self.last_frame)  # past the last frame, it stays on screen
        # Fixed-point notation: ffmpeg refuses exponents such as 5e-05.
        command = [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            f"{time:.6f}",
            "-i",
            str(self.video),
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "-q:v",
            "3",
            "-",
        ]
        return subprocess.run(command, capture_output=True, check=True).stdout


def make_validate(total: float, segments: list[Segment]):
    """Stands in for the worker's `validate`.

    The rules of any scenario, listed in agent/README.md.
    """

    def validate(scenario: Any) -> list[str]:
        errors = type_errors(scenario)
        if errors:
            return errors  # the other rules rely on the types
        steps, speedups = scenario["steps"], scenario["speedups"]
        if not steps:
            errors.append("there is no step")
        for kind, items in (("step", steps), ("speed-up", speedups)):
            for index, item in enumerate(items, start=1):
                if not 0 <= item["start"] < item["end"] <= total:
                    errors.append(
                        f"{kind} {index}: the interval must satisfy "
                        f"0 <= start < end <= {total}"
                    )
        for index in range(1, len(steps)):
            if steps[index]["start"] < steps[index - 1]["end"]:
                errors.append(f"step {index + 1} starts before the end of step {index}")
        ordered = sorted(
            enumerate(speedups, start=1), key=lambda pair: pair[1]["start"]
        )
        for (first, before), (second, after) in pairwise(ordered):
            if after["start"] < before["end"]:
                errors.append(f"speed-ups {first} and {second} overlap")
        kept: list[list[float]] = []  # the steps, touching steps merged
        for step in sorted(steps, key=lambda step: step["start"]):
            if kept and step["start"] <= kept[-1][1]:
                kept[-1][1] = max(kept[-1][1], step["end"])
            else:
                kept.append([step["start"], step["end"]])
        for index, speedup in enumerate(speedups, start=1):
            if speedup["factor"] <= 1:
                errors.append(f"speed-up {index}: the factor must be greater than 1")
            for number, segment in enumerate(segments):
                if segment.start < speedup["end"] and speedup["start"] < segment.end:
                    errors.append(
                        f"speed-up {index} overlaps transcript segment {number}"
                    )
            if not any(
                start <= speedup["start"] and speedup["end"] <= end
                for start, end in kept
            ):
                errors.append(
                    f"speed-up {index} is not inside the steps: "
                    "what lies outside them is cut"
                )
        return errors

    return validate


def type_errors(scenario: Any) -> list[str]:
    """Structure and types of the draft scenario format."""
    if not isinstance(scenario, dict):
        return ["the scenario must be an object"]
    errors = [
        f"missing field `{key}`" for key in SCHEMA["required"] if key not in scenario
    ]
    if errors:
        return errors
    if not isinstance(scenario["title"], str):
        errors.append("`title` must be a string")
    if not isinstance(scenario["steps"], list) or not isinstance(
        scenario["speedups"], list
    ):
        return [*errors, "`steps` and `speedups` must be lists"]
    for index, step in enumerate(scenario["steps"], start=1):
        if (
            not isinstance(step, dict)
            or {"start", "end", "title", "text", "evidence"} - step.keys()
        ):
            errors.append(f"step {index} needs start, end, title, text and evidence")
        elif not (
            is_number(step["start"])
            and is_number(step["end"])
            and isinstance(step["title"], str)
            and isinstance(step["text"], str)
        ):
            errors.append(
                f"step {index}: start and end must be numbers, title and text strings"
            )
        elif not evidence_is_well_typed(step["evidence"]):
            errors.append(
                f"step {index}: evidence needs `segments`, a list of integers, "
                "and `frames`, a list of numbers"
            )
    for index, speedup in enumerate(scenario["speedups"], start=1):
        if not isinstance(speedup, dict) or {"start", "end", "factor"} - speedup.keys():
            errors.append(f"speed-up {index} needs start, end and factor")
        elif not all(is_number(speedup[key]) for key in ("start", "end", "factor")):
            errors.append(f"speed-up {index}: start, end and factor must be numbers")
    return errors


def evidence_is_well_typed(evidence: Any) -> bool:
    """As in JSON Schema, an integer may be written 3.0."""
    return (
        isinstance(evidence, dict)
        and isinstance(evidence.get("segments"), list)
        and isinstance(evidence.get("frames"), list)
        and all(
            is_number(number) and float(number).is_integer()
            for number in evidence["segments"]
        )
        and all(is_number(time) for time in evidence["frames"])
    )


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
    frames = FfmpegFrames(video)  # can fail: before creating the run directory
    print(f"{total:.1f} s, {len(segments)} segments, {len(changes)} screen changes")

    client = OpenAI(base_url="https://llm.aristote.education/v1", api_key=api_key())
    inputs = AgentInputs(
        duration=total, segments=segments, screen_changes=changes, context=context
    )
    started = time.monotonic()
    output = (
        ROOT
        / "data"
        / "runs"
        / directory.name
        / datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
    )
    output.mkdir(parents=True)
    try:
        result = propose_scenario(
            inputs, frames, SCHEMA, make_validate(total, segments), client
        )
    except AgentError as error:
        (output / "history.json").write_text(
            json.dumps(error.messages, ensure_ascii=False, indent=2)
        )
        sys.exit(f"Failed after {time.monotonic() - started:.0f} s: {error}")

    (output / "scenario.json").write_text(
        json.dumps(result.scenario, ensure_ascii=False, indent=2)
    )
    (output / "history.json").write_text(
        json.dumps(result.messages, ensure_ascii=False, indent=2)
    )
    calls = sum(message["role"] == "assistant" for message in result.messages)
    print(
        f"Done in {time.monotonic() - started:.0f} s, {calls} model calls. "
        f"Written to {output}/"
    )
    print(json.dumps(result.scenario, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
