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

MAX_CALLS = 15
MAX_FRAMES = 100
OVERVIEW_STEP = 3  # seconds between the frames sent at first, at most
END_MARGIN = 1  # seconds left out at the end of the overview
FRAME_WIDTH = 1280  # wider frames are scaled down before they are sent
TOLERANCE = 0.11  # seconds
CHARACTERS_PER_SECOND = 18
MIN_SPOKEN_WORDS = 5  # the voice garbles shorter sentences
# The intro and the conclusion stay short: viewers skip a long introduction.
MAX_BOOKEND_CHARACTERS = 160  # about 9 s of speech
BOOKENDS = ("intro", "outro")

STILL_SECONDS = 2  # shorter still passages are normal
SPARE_SECONDS = 3  # still time a step may keep beyond its narration

NUMBER, STRING = {"type": "number"}, {"type": "string"}


SPEECH = {
    "type": "object",
    "properties": {"narration": STRING, "spoken": STRING},
    "required": ["narration", "spoken"],
}


def items(**properties: Any) -> dict[str, Any]:
    return {
        "type": "array",
        "items": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
        },
    }


TOOLS = [
    tool(
        "view_frames",
        "Look at up to 8 frames, at times in seconds.",
        times={"type": "array", "items": NUMBER},
    ),
    tool(
        "submit",
        "Hand in the plan. Code checks it; errors are returned to you.",
        title=STRING,
        steps=items(
            start=NUMBER,
            end=NUMBER,
            title=STRING,
            narration=STRING,
            spoken=STRING,
            zoom=STRING,
        ),
        cuts=items(start=NUMBER, end=NUMBER, reason=STRING),
        intro=SPEECH,
        outro=SPEECH,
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


def too_short(spoken: str) -> bool:
    """As in the frontend, frontend/src/spokenWords.ts."""
    return len(re.findall(r"\S*\w\S*", spoken)) < MIN_SPOKEN_WORDS


def bookend_errors(plan: dict[str, Any]) -> list[str]:
    """The intro and the conclusion are optional, so that older plans stay valid."""
    errors = []
    for name in BOOKENDS:
        if name not in plan:
            continue
        part = plan[name]
        if not isinstance(part, dict) or any(
            not isinstance(part.get(field), str) for field in ("narration", "spoken")
        ):
            errors.append(f"{name} must have narration and spoken texts")
            continue
        for field in ("narration", "spoken"):
            if not part[field].strip():
                errors.append(f"{name}: {field} is empty")
        if too_short(part["spoken"]):
            errors.append(
                f"{name}: spoken needs at least {MIN_SPOKEN_WORDS} words, the voice "
                "garbles shorter sentences"
            )
        if len(part["spoken"]) > MAX_BOOKEND_CHARACTERS:
            errors.append(
                f"{name}: spoken has more than {MAX_BOOKEND_CHARACTERS} characters, "
                "keep it short"
            )
    return errors


def plan_errors(
    plan: dict[str, Any], duration: float, still: list[tuple[float, float]]
) -> list[str]:
    """Steps and cuts must cover the recording exactly once."""
    errors = bookend_errors(plan)
    if not plan["steps"]:
        errors.append("there is no step")
    for i, step in enumerate(plan["steps"], 1):
        for field in ("title", "narration", "spoken"):
            if not step[field].strip():
                errors.append(f"step {i}: {field} is empty")
        if too_short(step["spoken"]):
            errors.append(
                f"step {i}: spoken needs at least {MIN_SPOKEN_WORDS} words, the voice "
                "garbles shorter sentences"
            )
        length = step["end"] - step["start"]
        speech = len(step["spoken"]) / CHARACTERS_PER_SECOND
        if speech > 2 * length + 1:
            errors.append(
                f"step {i}: about {speech:.0f} s of speech for {length:.1f} s of video"
            )
        waiting = sum(
            max(0, min(step["end"], end) - max(step["start"], start))
            for start, end in still
        )
        if min(waiting, length - speech) > SPARE_SECONDS:
            errors.append(
                f"step {i} lasts {length:.1f} s, {waiting:.1f} s of it still, for "
                f"about {speech:.0f} s of speech: cut the useless waiting, and split "
                "the step if needed"
            )
    position = 0.0
    for part in sorted(plan["steps"] + plan["cuts"], key=lambda part: part["start"]):
        if part["end"] <= part["start"]:
            errors.append(f"{part['start']}-{part['end']}: the end is not after")
        if abs(part["start"] - position) > TOLERANCE:
            errors.append(f"gap or overlap between {position} and {part['start']} s")
        position = part["end"]
    if abs(position - duration) > TOLERANCE:
        errors.append(f"the plan ends at {position} s, the recording at {duration} s")
    return errors


def validate_plan(
    plan: Any, duration: float, still: list[tuple[float, float]]
) -> list[str]:
    """Validate the external JSON shape before applying timing checks."""
    import math

    if (
        not isinstance(plan, dict)
        or not isinstance(plan.get("title"), str)
        or not plan["title"].strip()
    ):
        return ["plan must be an object with a nonempty title"]
    for group, fields in (
        ("steps", ("title", "narration", "spoken", "zoom")),
        ("cuts", ("reason",)),
    ):
        if not isinstance(plan.get(group), list):
            return [f"{group} must be an array"]
        for index, part in enumerate(plan[group], 1):
            if not isinstance(part, dict):
                return [f"{group} {index} must be an object"]
            for field in ("start", "end"):
                value = part.get(field)
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or not 0 <= value <= duration + TOLERANCE
                ):
                    return [f"{group} {index}: invalid {field}"]
            if any(not isinstance(part.get(field), str) for field in fields):
                return [f"{group} {index}: missing or invalid text field"]
            if (
                group == "steps"
                and index > 1
                and part["start"] <= plan[group][index - 2]["start"]
            ):
                return ["steps must be in chronological order"]
    return plan_errors(plan, duration, still)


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
            errors = validate_plan(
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
    options.output.mkdir(parents=True, exist_ok=True)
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
                elif errors := validate_plan(args, duration, still):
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
                    # accepted rather than rejected until the call limit.
                    plan = json.dumps(args, ensure_ascii=False, indent=2)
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
