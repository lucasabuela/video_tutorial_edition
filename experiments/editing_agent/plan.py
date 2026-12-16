"""Ask a model for the steps, cuts and voice-over of a screen recording.

The recording's own sound is not used: a synthetic voice replaces it.

Frames are sent to the model provider (Aristote, or OpenAI for Terra): run `redact.py`
on the recording first.

Usage: uv run python experiments/editing_agent/plan.py VIDEO OUTPUT_DIR [--model NAME]
"""

import argparse
import base64
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import backend_path  # noqa: F401  (before `backend`)
from trial import (
    ARISTOTE_MODEL,
    HERE,
    ToolTrace,
    add_usage,
    call_model,
    check_budget,
    event,
    make_client,
    media_duration,
    request_options,
    save_usage,
    tool,
)

from backend.plan.format import (
    InvalidPlan,
    Plan,
    RecordingFacts,
    tool_parameters,
    validate_plan,
)

MAX_CALLS = 15
MAX_FRAMES = 100
OVERVIEW_STEP = 3  # seconds between the frames sent at first, at most
END_MARGIN = 1  # seconds left out at the end of the overview
FRAME_WIDTH = 1280  # wider frames are scaled down before they are sent
STILL_SECONDS = 2  # shorter still passages are normal
# Saved for the worker, which keeps them on the plan job: the API checks the user's
# corrections against them without running ffmpeg (decision 0015).
STILL_FILE = "still.json"

NUMBER = {"type": "number"}

TOOLS = [
    tool(
        "view_frames",
        "Look at up to 8 frames, at times in seconds.",
        times={"type": "array", "items": NUMBER},
    ),
    # The format is the backend's: see backend/plan/format.py.
    tool(
        "submit",
        "Hand in the plan. Code checks it; errors are returned to you.",
        **tool_parameters()["properties"],
    ),
]


def still_passages(video: Path) -> list[tuple[float, float]]:
    """When nothing moves on screen. A fact for the model, which decides the cuts."""
    log = subprocess.run(
        [
            *("ffmpeg", "-hide_banner", "-i", str(video), "-vf"),
            *(f"freezedetect=n=0.0005:d={STILL_SECONDS}", "-f", "null", "-"),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stderr
    starts = re.findall(r"freeze_start: ([0-9.]+)", log)
    ends = re.findall(r"freeze_end: ([0-9.]+)", log)
    # The last passage has no end if it lasts until the end of the recording.
    return [(float(a), float(b)) for a, b in zip(starts, ends, strict=False)]


def plan_errors(
    plan: Any, duration: float, still: list[tuple[float, float]]
) -> list[str]:
    """The backend's errors, as text for the model or the terminal."""
    try:
        validate_plan(plan, RecordingFacts(duration, still))
    except InvalidPlan as error:
        return [str(item) for item in error.errors]
    return []


def frames(video: Path, times: list[float]) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    for time in times:
        result = subprocess.run(
            [
                *("ffmpeg", "-v", "error", "-ss", f"{time:.3f}", "-i", str(video)),
                # Fewer image tokens for large screens; never enlarged.
                *("-vf", f"scale='min({FRAME_WIDTH},iw)':-2"),
                *(
                    "-frames:v",
                    "1",
                    "-f",
                    "image2pipe",
                    "-c:v",
                    "mjpeg",
                    "-q:v",
                    "3",
                    "-",
                ),
            ],
            capture_output=True,
        )
        image = result.stdout
        # Near the end, the picture may already have stopped while the sound goes on.
        if result.returncode or not image:
            raise ValueError(f"no frame found at {time:.3f} s")
        url = "data:image/jpeg;base64," + base64.b64encode(image).decode()
        parts.append({"type": "text", "text": f"Frame at {time:.1f} s:"})
        parts.append({"type": "image_url", "image_url": {"url": url}})
    return parts


def overview_times(duration: float, count: int) -> list[float]:
    """Spread at most `count` frames over the whole recording, every 3 s or more.

    A fixed 3 s step would show only the first `3 * count` seconds of a long one.
    The last second is left out: the picture often stops a little before the sound,
    and ffmpeg finds no frame there.
    """
    end = duration - END_MARGIN
    step = max(OVERVIEW_STEP, end / count)
    return [index * step for index in range(count) if index * step < end]


def review_times(
    steps: list[dict[str, Any]], duration: float, budget: int
) -> list[float]:
    """Returns the times of the frames used to review a valid plan.

    Start, middle and end of each step; fewer per step when they do not fit in the
    `budget` of frames left, and none when it is spent.
    """
    bounds = [(s["start"], min(s["end"], duration) - 0.1) for s in steps]
    for picks in ((0.0, 0.5, 1.0), (0.0, 1.0), (0.5,)):
        if len(picks) * len(bounds) <= budget:
            return [start + p * (end - start) for start, end in bounds for p in picks]
    return [(start + end) / 2 for start, end in bounds][: max(budget, 0)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--validate-only", type=Path, metavar="PLAN")
    parser.add_argument("--model", default=ARISTOTE_MODEL)
    options = parser.parse_args()
    if options.validate_only:
        try:
            errors = plan_errors(
                json.loads(options.validate_only.read_text()),
                media_duration(options.video),
                still_passages(options.video),
            )
        except (ValueError, OSError) as error:
            raise SystemExit(f"Invalid plan: {error}") from error
        if errors:
            raise SystemExit("Invalid plan:\n- " + "\n- ".join(errors))
        event("plan", "Plan valid")
        return
    if options.output is None:
        parser.error("OUTPUT_DIR is required unless --validate-only is used")
    client = make_client(options.model)
    event("plan", "Inspecting recording")
    duration = float(
        subprocess.run(
            [
                *("ffprobe", "-v", "error", "-show_entries", "format=duration"),
                *("-of", "csv=p=0", str(options.video)),
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    still = still_passages(options.video)
    options.output.mkdir(parents=True, exist_ok=True)
    (options.output / STILL_FILE).write_text(json.dumps(still))
    facts = f"The recording lasts {duration:.1f} s. Still passages, in seconds: "
    facts += ", ".join(f"{start:.1f}-{end:.1f}" for start, end in still) or "none"
    reviewed = False
    overview = overview_times(duration, MAX_FRAMES // 2)
    sent = len(overview)
    messages: list[Any] = [
        {"role": "system", "content": (HERE / "prompts/plan.md").read_text()},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": facts},
                *frames(options.video, overview),
            ],
        },
    ]
    tokens = {"input": 0, "cached": 0, "output": 0}
    for call_number in range(1, MAX_CALLS + 1):
        check_budget(options.model, tokens, messages)
        event("plan", f"Model call {call_number}", frames=sent)
        response = call_model(
            client,
            model=options.model,
            messages=messages,
            tools=TOOLS,
            timeout=600,
            **request_options(options.model),
        )
        add_usage(tokens, response)
        save_usage(options.output, "plan", options.model, tokens, call_number)
        reply = response.choices[0].message
        messages.append(reply.model_dump(exclude_none=True))
        if not reply.tool_calls:
            messages.append({"role": "user", "content": "Use a tool, or submit."})
            continue
        images: list[dict[str, Any]] = []
        for index, call in enumerate(reply.tool_calls, 1):
            trace = ToolTrace("plan", f"{call_number}-{index}", call.function.name)
            try:
                args = json.loads(call.function.arguments)
                if call.function.name == "view_frames":
                    times = [float(time) for time in args["times"]][:8]
                    if any(not 0 <= time < duration for time in times):
                        raise ValueError(f"times must be between 0 and {duration}")
                    if sent + len(times) > MAX_FRAMES:
                        raise ValueError("frame limit reached: submit the plan")
                    sent += len(times)
                    images += frames(options.video, times)
                    text = "The frames are in the next message."
                elif errors := plan_errors(args, duration, still):
                    text = "Rejected:\n- " + "\n- ".join(errors)
                elif not reviewed and (
                    times := review_times(args["steps"], duration, MAX_FRAMES - sent)
                ):
                    (options.output / "first-plan.json").write_text(
                        json.dumps(args, ensure_ascii=False, indent=2)
                    )
                    sent += len(times)
                    images += frames(options.video, times)
                    reviewed = True
                    text = (
                        "Valid. Now review it: frames of each step (start, middle and "
                        "end while the frame budget allows) are in the next message. "
                        "Is every gesture, name and typed text really visible? Does "
                        "each step contain its action, and end on its visible result, "
                        "not on an empty or loading window? Fix what is wrong, then "
                        "submit again."
                    )
                else:
                    # Reviewed, or no frame left to review it with: a valid plan is
                    # accepted rather than rejected until the call limit. Saved as the
                    # backend reads it: unknown fields dropped.
                    plan = json.dumps(
                        Plan.model_validate(args).as_data(),
                        ensure_ascii=False,
                        indent=2,
                    )
                    (options.output / "plan.json").write_text(plan)
                    (options.output / "result.json").write_text(
                        (options.output / "plan-result.json").read_text()
                    )
                    event("plan", "Plan accepted", model_calls=call_number, frames=sent)
                    trace.finish("Accepted.")
                    return
            except (KeyError, TypeError, ValueError) as error:
                text = f"Error: {type(error).__name__}: {error}"
            trace.finish(text)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": text})
        if images:
            messages.append({"role": "user", "content": images})
    raise SystemExit("No accepted plan: call limit reached.")


if __name__ == "__main__":
    main()
