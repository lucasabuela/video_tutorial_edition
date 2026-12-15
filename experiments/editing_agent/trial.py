"""Compare ways for a model to dress the same approved cut with HyperFrames.

- free: the model writes the HyperFrames project itself, with bash.
- skills: like free, with the official HyperFrames skills.
- templates: the model fills in values; `templates.py` writes the HTML.

Same brief, limits and final checks. See README.md.

Usage: uv run python experiments/editing_agent/trial.py VARIANT --model NAME
       uv run python experiments/editing_agent/trial.py VARIANT --dry-run

Add `--local http://127.0.0.1:8080/v1` for a model served on this computer.
"""

import argparse
import base64
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import time
from array import array
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from math import sqrt
from operator import mul
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from openai import APIConnectionError, APIStatusError, OpenAI
from responses_client import ResponsesClient
from sandbox import IMAGE, OUTPUT_LIMIT, Sandbox
from templates import EDIT_SCHEMA, edit_errors, render_html

HERE = Path(__file__).parent
ROOT = HERE.parents[1]
POC = (
    ROOT
    / "POC/videos"
    / (
        "YTDown.com_YouTube_Media_6YfZ_gcmdtE_"
        "Tutoriel-Regressi-Fonctions-basiques_001_720p"
    )
)

MAX_CALLS = 40
MAX_IMAGES = 40
MAX_SECONDS = 1800
MAX_DOLLARS = 2.0
CALL_SECONDS = 300  # per model call
RENDER_SECONDS = 900  # per final render
# The project's sovereign model, as in agent/runtime.py and scripts/try_agent.py.
ARISTOTE_URL = "https://llm.aristote.education/v1"
ARISTOTE_MODEL = "qwen-3.8-27b"
OPENAI_URL = "https://api.openai.com/v1"
ARISTOTE_RETRIES = 30  # about 4 minutes: it sometimes answers 500 for a while
# Aristote and models running on this computer have no price here, but may be slow.
SLOW_MAX_SECONDS = 5400
SLOW_CALL_SECONDS = 1200
# Not versioned: see README.md. The limit lets a whole reference be read at once.
SKILLS = ROOT / "data/hyperframes-skills"
SKILLS_OUTPUT_LIMIT = 16_000
# Qwen gives positions between 0 and 1000 even when asked for pixels.
QWEN_HINT = (
    "\n## Positions in images\n\nYou naturally locate things on a 0-1000 scale. "
    "Convert to pixels before use: x * {x}, y * {y}.\n"
)
# Dollars per million tokens (input, cached input, output), read on 2026-12-13 on
# OpenAI's model pages. Input is counted at the cache write price, the highest.
PRICES = {"gpt-6.2-sol": (2.5, 0.1, 10.0), "gpt-6.1-terra": (1.25, 0.05, 5.0)}
RENDER = "hyperframes render --quality draft --video-frame-format png --workers 3"

# The scenario the user would have approved. Times are in the recording.
STEPS = [
    {"start": 80.8, "end": 94.3, "title": "Afficher le graphique"},
    {"start": 100.3, "end": 113.5, "title": "Choisir les axes"},
    {"start": 121.1, "end": 141.1, "title": "Personnaliser la courbe"},
]
DURATION = round(sum(step["end"] - step["start"] for step in STEPS), 3)


def build_base(output: Path) -> None:
    """Cut and join the steps. This is code's job: the model never cuts."""
    filters, joined = [], ""
    for i, step in enumerate(STEPS):
        start, end = step["start"], step["end"]
        filters.append(
            f"[0:v]trim={start}:{end},setpts=PTS-STARTPTS,fps=30[v{i}];"
            f"[0:a]atrim={start}:{end},asetpts=PTS-STARTPTS,"
            f"afade=t=in:d=0.01,afade=t=out:st={end - start - 0.01}:d=0.01[a{i}]"
        )
        joined += f"[v{i}][a{i}]"
    graph = ";".join(filters) + f";{joined}concat=n={len(STEPS)}:v=1:a=1[v][a]"
    subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-y", "-i", str(POC / "source.mp4")),
            *("-filter_complex", graph, "-map", "[v]", "-map", "[a]"),
            *("-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-g", "30"),
            *("-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(output)),
        ],
        check=True,
    )


def brief() -> str:
    """The same request for both variants, with times in the base video."""
    entries = json.loads((POC / "transcript.json").read_text())["transcription"]
    steps, lines, offset = [], [], 0.0
    for step in STEPS:
        shift = offset - step["start"]
        steps.append(
            f"- {step['start'] + shift:.1f}-{step['end'] + shift:.1f} s: "
            f"{step['title']}"
        )
        for entry in entries:
            start = entry["offsets"]["from"] / 1000
            end = entry["offsets"]["to"] / 1000
            if step["start"] <= start and end <= step["end"]:
                lines.append(
                    f"[{start + shift:.1f}-{end + shift:.1f}] {entry['text'].strip()}"
                )
        offset += step["end"] - step["start"]
    return (
        (HERE / "prompts/brief.md")
        .read_text()
        .format(duration=DURATION, steps="\n".join(steps), transcript="\n".join(lines))
    )


def tool(name: str, description: str, **properties: Any) -> dict[str, Any]:
    parameters = {
        "type": "object",
        "properties": properties,
        "required": list(properties),
    }
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": parameters,
        },
    }


SUBMIT = "Hand in the edit. Code checks and renders it; errors are returned to you."
TOOLS = {
    "free": [
        tool(
            "bash",
            "Run a command in the project directory, /work. 240 s at most.",
            command={"type": "string"},
        ),
        tool(
            "view_image",
            "Look at a PNG or JPEG file of the container.",
            path={"type": "string"},
        ),
        tool("submit", SUBMIT),
    ],
    "templates": [
        tool(
            "view_video",
            "Look at the video without any edit, at a time in seconds.",
            time={"type": "number"},
        ),
        tool(
            "preview",
            "Look at the result of an edit, at up to 4 times in seconds.",
            edit=EDIT_SCHEMA,
            times={"type": "array", "items": {"type": "number"}},
        ),
        tool("submit", SUBMIT, edit=EDIT_SCHEMA),
    ],
}
TOOLS["skills"] = TOOLS["free"]


def system_prompt(variant: str) -> str:
    if variant != "skills":
        return (HERE / f"prompts/{variant}.md").read_text()
    main_skill = (SKILLS / "hyperframes/SKILL.md").read_text()
    return (
        (HERE / "prompts/free.md").read_text()
        + (HERE / "prompts/skills.md").read_text()
        + f'<skill name="hyperframes">\n{main_skill}\n</skill>\n'
    )


class Trial:
    def __init__(self, variant: str, sandbox: Sandbox, base: Path, output: Path):
        self.variant = variant
        self.sandbox = sandbox
        self.base = base
        self.output = output
        self.images_sent = 0
        self.rejections = 0

    def run_tool(
        self, name: str, args: dict[str, Any]
    ) -> tuple[str, list[bytes], bool]:
        """Return the text for the model, the images, and whether the job is done."""
        if name not in {spec["function"]["name"] for spec in TOOLS[self.variant]}:
            return f"Error: unknown tool {name}.", [], False
        if name == "bash":
            code, text = self.sandbox.bash(str(args["command"]))
            return f"exit code {code}\n{text}", [], False
        if name == "view_image":
            return (
                "The image is in the next message.",
                [self.read_image(str(args["path"]))],
                False,
            )
        if name == "view_video":
            at = float(args["time"])
            if not 0 <= at < DURATION:
                return f"Error: time must be between 0 and {DURATION}.", [], False
            code, text = self.sandbox.bash(
                f"ffmpeg -v error -y -ss {at:.3f} -i assets/base.mp4 "
                "-frames:v 1 /tmp/view.png"
            )
            if code:
                return f"Error: {text}", [], False
            return (
                "The image is in the next message.",
                [self.read_image("/tmp/view.png")],
                False,
            )
        if self.variant == "templates":
            errors = edit_errors(args["edit"], DURATION)
            if errors:
                self.rejections += name == "submit"
                return "Error:\n- " + "\n- ".join(errors), [], False
            self.sandbox.write("/work/index.html", render_html(args["edit"], DURATION))
        if name == "preview":
            times = [float(time) for time in args["times"]][:4]
            return self.snapshot(times)
        errors = self.final_errors()
        if errors:
            self.rejections += 1
            return "Rejected:\n- " + "\n- ".join(errors), [], False
        return "Accepted.", [], True

    def snapshot(self, times: list[float]) -> tuple[str, list[bytes], bool]:
        at = ",".join(f"{time:.3f}" for time in times)
        code, text = self.sandbox.bash(
            f"rm -rf /tmp/snap; hyperframes snapshot --at {at} --no-end -o /tmp/snap "
            ">/tmp/snap.log 2>&1 || { tail -c 2000 /tmp/snap.log; exit 1; }; "
            "ls /tmp/snap/frame-*.png"
        )
        if code:
            return f"Error: {text}", [], False
        return (
            f"The images at {at} s are in the next message.",
            [self.read_image(path) for path in text.split()],
            False,
        )

    def read_image(self, path: str) -> bytes:
        image = self.sandbox.read(path, limit=10_000_000)
        if not image.startswith((b"\x89PNG", b"\xff\xd8")):
            raise ValueError(f"{path} is not a PNG or JPEG image")
        return image

    def final_errors(self) -> list[str]:
        """The gate, identical for both variants. Keeps the video if it passes."""
        self.sandbox.save_project(self.output / "project")
        if errors := project_reference_errors(self.output / "project"):
            return errors
        code, text = self.sandbox.bash(
            "hyperframes check --json > /tmp/check.json 2>/dev/null"
        )
        report = self.sandbox.read("/tmp/check.json")
        (self.output / "check.json").write_bytes(report)
        if code:
            return [f"`hyperframes check` failed: {text}{summary(report)}"]
        event("rendering", "stage:rendering")
        code, text = self.sandbox.bash(
            f"{RENDER} -o /tmp/final.mp4", timeout=RENDER_SECONDS
        )
        if code:
            return [f"the render failed: {text[-3000:]}"]
        video = self.output / "final.mp4"
        video.write_bytes(self.sandbox.read("/tmp/final.mp4"))
        event("edit", "Checking preserved voice")
        errors = voice_errors(self.base, video)
        self.sandbox.bash("cat index.html compositions/*.html > /tmp/project.html")
        (self.output / "project.html").write_bytes(
            self.sandbox.read("/tmp/project.html")
        )
        return errors


def project_reference_errors(project: Path) -> list[str]:
    """Reject explicit external dependencies in the portable offline project."""
    errors = []
    pattern = re.compile(
        r"(?:src|href)\s*=\s*[\"']\s*(?:https?:)?//"
        r"|url\(\s*[\"']?\s*(?:https?:)?//"
        r"|(?:fetch|importScripts)\(\s*[\"']\s*(?:https?:)?//",
        re.IGNORECASE,
    )
    for path in project.rglob("*"):
        if path.suffix.lower() in {".html", ".css", ".js", ".mjs"} and pattern.search(
            path.read_text(errors="replace")
        ):
            errors.append(
                f"external dependency in {path.relative_to(project)}: "
                "bundle assets locally"
            )
    return errors


def summary(report: bytes) -> str:
    """The errors of `hyperframes check`, without its long details."""
    try:
        data = json.loads(report)
    except ValueError:
        return report[:3000].decode(errors="replace")
    found: list[str] = []

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            if value.get("severity") == "error":
                found.append(json.dumps(value, ensure_ascii=False)[:600])
            else:
                for item in value.values():
                    visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(data)
    return "\n".join(found[:8]) or json.dumps(data)[:3000]


def qwen_hint(base: Path | None) -> str:
    """Tells Qwen how to turn its 0-1000 positions into pixels of the base video."""
    if base is None:
        width, height = 1280, 696  # the POC recording, cut by build_base
    else:
        result = subprocess.run(
            [
                *("ffprobe", "-v", "error", "-select_streams", "v:0"),
                *("-show_entries", "stream=width,height", "-of", "csv=p=0:s=x"),
                str(base),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        width, height = map(int, result.stdout.strip().split("x"))
    return QWEN_HINT.format(x=width / 1000, y=height / 1000)


def media_duration(path: Path) -> float:
    result = subprocess.run(
        [
            *("ffprobe", "-v", "error", "-show_entries", "format=duration"),
            *("-of", "csv=p=0", str(path)),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(result.stdout)


def voice_errors(base: Path, video: Path) -> list[str]:
    """The approved cut must survive: same duration, and the same voice in sync."""
    durations = [media_duration(path) for path in (base, video)]
    if abs(durations[0] - durations[1]) > 0.15:
        return [f"the video lasts {durations[1]:.2f} s instead of {durations[0]:.2f} s"]
    rate = 4000
    sounds = []
    for path in (base, video):
        result = subprocess.run(
            [
                *("ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1"),
                *("-ar", str(rate), "-f", "s16le", "-"),
            ],
            capture_output=True,
        )
        if result.returncode or not result.stdout:
            return ["the video has no sound: keep the base video's voice"]
        sounds.append(array("h", result.stdout))
    before, after = sounds
    size = 2 * rate
    worst, worst_at = 1.0, 0.0
    for start in range(0, min(map(len, sounds)) - size, size):
        part = before[start : start + size]
        if norm(part) / sqrt(size) < 200:  # near silence: nothing to compare
            continue
        # 50 ms either way: encoders may shift the sound slightly.
        best = max(
            similarity(part, after[start + lag : start + lag + size])
            for lag in range(-200 if start else 0, 201, 4)
        )
        if best < worst:
            worst, worst_at = best, start / rate
    if worst < 0.8:
        return [
            f"the voice differs from the base video around {worst_at:.0f} s "
            f"(similarity {worst:.2f}): do not cut, move, mute or cover it"
        ]
    return []


def norm(samples: array[int]) -> float:
    return sqrt(sum(map(mul, samples, samples)))


def similarity(first: array[int], second: array[int]) -> float:
    scale = norm(first) * norm(second)
    return sum(map(mul, first, second)) / scale if scale else 0.0


def run(
    trial: Trial,
    client: Any,
    model: str,
    slow: bool = False,
    project: Path | None = None,
    revision_request: str | None = None,
) -> dict[str, Any]:
    """The agent loop. Always returns the measures, whatever happens."""
    prompt = system_prompt(trial.variant) + (
        qwen_hint(project / "base.mp4" if project else None) if "qwen" in model else ""
    )
    max_seconds = SLOW_MAX_SECONDS if slow else MAX_SECONDS
    call_seconds = SLOW_CALL_SECONDS if slow else CALL_SECONDS
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": prompt},
        {
            "role": "user",
            "content": (project / "brief.md").read_text() if project else brief(),
        },
    ]
    if revision_request:
        messages.append(
            {
                "role": "user",
                "content": "Revise the existing project already in /work. "
                "Preserve the verified base video and its voice. Requested changes:\n"
                + revision_request,
            }
        )
    tokens = {"input": 0, "cached": 0, "output": 0}
    started, calls, tool_errors, outcome = time.monotonic(), 0, 0, "call limit reached"
    try:
        while calls < MAX_CALLS:
            if time.monotonic() - started > max_seconds:
                outcome = "time limit reached"
                break
            if (cost(model, tokens) or 0) > MAX_DOLLARS:
                event("provider", "budget_exceeded", limit="dollars")
                outcome = "cost limit reached"
                break
            check_budget(model, tokens, messages)
            event("edit", f"Model call {calls + 1}")
            response = call_model(
                client,
                model=model,
                messages=messages,
                tools=TOOLS[trial.variant],
                timeout=call_seconds,
                **request_options(model),
            )
            calls += 1
            if response.usage:
                tokens["input"] += response.usage.prompt_tokens
                tokens["output"] += response.usage.completion_tokens
                details = response.usage.prompt_tokens_details
                tokens["cached"] += (details and details.cached_tokens) or 0
            reply = response.choices[0].message
            messages.append(reply.model_dump(exclude_none=True))
            if not reply.tool_calls:
                messages.append({"role": "user", "content": "Use a tool, or submit."})
                continue
            images: list[bytes] = []
            done = False
            for index, call in enumerate(reply.tool_calls, 1):
                trace = ToolTrace("edit", f"{calls}-{index}", call.function.name)
                try:
                    args = json.loads(call.function.arguments or "{}")
                    text, new, done = trial.run_tool(call.function.name, args)
                except Exception as error:  # a wrong call must not end the trial
                    text, new = f"Error: {type(error).__name__}: {error}", []
                tool_errors += text.startswith("Error")
                trace.finish(text)
                messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": text}
                )
                if done:
                    break
                images += new
            if done:
                outcome = "accepted"
                break
            room = MAX_IMAGES - trial.images_sent
            if images:
                # OpenAI refuses images in tool messages: they follow, as the user's.
                trial.images_sent += len(images[:room])
                messages.append({"role": "user", "content": image_parts(images, room)})
    except Exception as error:  # API or Docker failure: keep the history
        outcome = f"failed: {type(error).__name__}: {error}"
    (trial.output / "history.json").write_text(
        json.dumps(messages, ensure_ascii=False, indent=1)
    )
    return {
        "variant": trial.variant,
        "model": model,
        "outcome": outcome,
        "seconds": round(time.monotonic() - started),
        "model_calls": calls,
        "tool_errors": tool_errors,
        "rejected_submissions": trial.rejections,
        "images": trial.images_sent,
        "tokens": tokens,
        "estimated_dollars": cost(model, tokens),
    }


def cost(model: str, tokens: dict[str, int]) -> float | None:
    """An upper estimate, or None if the model's prices are not known."""
    if model not in PRICES:
        return None
    full, cached, output = PRICES[model]
    total = (
        (tokens["input"] - tokens["cached"]) * full
        + tokens["cached"] * cached
        + tokens["output"] * output
    )
    return round(total / 1e6, 3)


def image_parts(images: list[bytes], room: int) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    for image in images[:room]:
        kind = "png" if image.startswith(b"\x89PNG") else "jpeg"
        data = base64.b64encode(image).decode()
        url = f"data:image/{kind};base64,{data}"
        parts.append({"type": "image_url", "image_url": {"url": url}})
    if len(images) > room:
        parts.append({"type": "text", "text": "Image limit reached: no more images."})
    return parts


# Conservative pilot guards; observed usage includes repeated conversation input.
TERRA_MAX_OUTPUT_TOKENS = 16_000
# Each call sends the whole conversation again, images included: about 92 000
# tokens per planning call on a 2-minute recording, mostly cached. 300 000 stopped
# a $0.18 plan at its 5th call; 2 000 000 lets planning reach its 15 calls, while
# the editing stage also stops at MAX_DOLLARS.
TERRA_MAX_OBSERVED_TOKENS = 2_000_000
TERRA_MAX_CONTEXT_ESTIMATE = 350_000


def request_options(model: str) -> dict[str, int]:
    return (
        {"max_completion_tokens": TERRA_MAX_OUTPUT_TOKENS}
        if model == "gpt-6.1-terra"
        else {}
    )


def check_budget(model: str, tokens: dict[str, int], messages: list[Any]) -> None:
    if model != "gpt-6.1-terra":
        return
    if tokens["input"] + tokens["output"] >= TERRA_MAX_OBSERVED_TOKENS:
        # The worker turns this event into `model_budget_exceeded` for the user.
        event("provider", "budget_exceeded", limit="tokens")
        raise RuntimeError("observed token limit reached")
    # Images use a conservative fixed allowance; base64 bytes are not text tokens.
    estimated = TERRA_MAX_OUTPUT_TOKENS
    for message in messages:
        content = message.get("content")
        if isinstance(content, list):
            for part in content:
                estimated += (
                    2500
                    if part.get("type") == "image_url"
                    else len(part.get("text", ""))
                )
        else:
            estimated += len(content or "")
        estimated += len(json.dumps(message.get("tool_calls", [])))
    if estimated > TERRA_MAX_CONTEXT_ESTIMATE:
        event("provider", "budget_exceeded", limit="context")
        raise RuntimeError("conservative context estimate limit reached")


def add_usage(tokens: dict[str, int], response: Any) -> None:
    if response.usage:
        tokens["input"] += response.usage.prompt_tokens
        tokens["output"] += response.usage.completion_tokens
        details = response.usage.prompt_tokens_details
        tokens["cached"] += (details and details.cached_tokens) or 0


def save_usage(
    output: Path, stage: str, model: str, tokens: dict[str, int], calls: int
) -> None:
    result = {
        "stage": stage,
        "model": model,
        "model_calls": calls,
        "tokens": tokens,
        "estimated_dollars": cost(model, tokens),
    }
    (output / f"{stage}-result.json").write_text(json.dumps(result, indent=2))


def event(stage: str, message: str, **fields: Any) -> None:
    print(
        "TUTOGEN_EVENT " + json.dumps({"stage": stage, "message": message, **fields}),
        flush=True,
    )


def call_model(client: Any, **kwargs: Any) -> Any:
    return call_provider(client.chat.completions.create, **kwargs)


def call_provider(request: Callable[..., Any], **kwargs: Any) -> Any:
    """Keep a safe provider diagnostic even when no tools were called."""
    try:
        return request(**kwargs)
    except APIStatusError as error:
        event("provider", "request_failed", status=error.status_code)
        raise
    except APIConnectionError as error:
        event("provider", "connection_failed", reason=connection_reason(error))
        raise


def connection_reason(error: BaseException) -> str:
    """Classify transport failures without returning exception text or URLs."""
    kinds: set[str] = set()
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, socket.gaierror):
            return "dns"
        if isinstance(current, ssl.SSLError):
            return "tls"
        kinds.add(type(current).__name__)
        current = current.__cause__ or current.__context__
    if "ProxyError" in kinds:
        return "proxy"
    if any("Timeout" in kind for kind in kinds):
        return "timeout"
    if "RemoteProtocolError" in kinds:
        return "disconnected"
    return "network"


@dataclass
class ToolTrace:
    """Emit metadata without including the arguments or the returned content."""

    stage: str
    call_id: str
    tool: str

    def __post_init__(self) -> None:
        self.started = time.monotonic()
        event(self.stage, "tool", tool=self.tool, call_id=self.call_id, state="running")

    def finish(self, result: str) -> None:
        if result.startswith("Rejected:"):
            state = "rejected"
        elif result.startswith("Error:") or re.match(r"^exit code (?!0\b)\d+", result):
            state = "failed"
        else:
            state = "succeeded"
        event(
            self.stage,
            "tool",
            tool=self.tool,
            call_id=self.call_id,
            state=state,
            elapsed_ms=round((time.monotonic() - self.started) * 1000),
        )


def make_client(model: str | None = None) -> Any:
    if model == ARISTOTE_MODEL:
        settings = {**dotenv_values(ROOT / ".env"), **os.environ}
        key = settings.get("ARISTOTE_API_KEY")
        if not key:
            raise SystemExit("ARISTOTE_API_KEY is missing from .env.")
        return OpenAI(api_key=key, base_url=ARISTOTE_URL, max_retries=ARISTOTE_RETRIES)

    client, base_url = openai_client()
    # Chat Completions is the common ground with other providers.
    return ResponsesClient(client) if base_url == OPENAI_URL else client


def openai_client() -> tuple[OpenAI, str]:
    """Return the client of OpenAI, or of the provider of OPENAI_BASE_URL."""
    settings = {**dotenv_values(ROOT / ".env"), **os.environ}
    key = settings.get("OPENAI_API_KEY")
    if not key:
        raise SystemExit("OPENAI_API_KEY is missing from .env, at the repository root.")
    base_url = (settings.get("OPENAI_BASE_URL") or "").strip().rstrip("/") or OPENAI_URL
    return OpenAI(api_key=key, base_url=base_url), base_url


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=list(TOOLS))
    parser.add_argument("--model", help="a model with vision and tool calls")
    parser.add_argument("--local", metavar="URL", help="a local model server's /v1")
    parser.add_argument("--project", type=Path, help="a directory from voice.py")
    parser.add_argument(
        "--output", type=Path, help="new output directory (must not exist)"
    )
    parser.add_argument(
        "--revise-from", type=Path, help="saved trial to copy and revise"
    )
    parser.add_argument(
        "--rerender-from", type=Path, help="render a saved project without a model"
    )
    revision = parser.add_mutually_exclusive_group()
    revision.add_argument("--revision-request")
    revision.add_argument("--revision-request-file", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="scripted, no API call")
    options = parser.parse_args()
    if options.rerender_from:
        if options.revise_from or options.project or options.model or options.dry_run:
            parser.error(
                "--rerender-from cannot be combined with model/project/revision"
            )
        options.project = options.rerender_from
    aristote = options.model == ARISTOTE_MODEL
    if options.revise_from and (
        options.project or options.variant == "templates" or options.dry_run
    ):
        parser.error(
            "--revise-from requires free/skills and a model, without --project"
        )
    revision_request = options.revision_request
    if options.revision_request_file:
        revision_request = options.revision_request_file.read_text()
    if bool(options.revise_from) != bool(revision_request and revision_request.strip()):
        parser.error("--revise-from requires a nonempty revision request")
    if saved := options.revise_from or options.rerender_from:
        options.project = saved
        if not (saved / "project/index.html").is_file():
            parser.error("prior trial has no saved project/index.html")
    if options.project and (options.dry_run or options.variant == "templates"):
        parser.error("--project only works with free or skills, and a model")
    if options.rerender_from:
        client = None
    elif options.dry_run:
        from dry_run import ScriptedClient

        client: Any = ScriptedClient(
            "templates" if options.variant == "templates" else "free", DURATION
        )
    elif options.model and options.local:
        # Never send the real key, nor repeat a call that was only slow.
        client = OpenAI(api_key="local", base_url=options.local, max_retries=0)
    elif options.model:
        client = make_client(options.model)
    else:
        parser.error("--model is required, except with --dry-run")

    model = options.model or "dry-run"
    name = f"{datetime.now():%Y-%m-%dT%H-%M-%S}-{options.variant}-{model}"
    if options.project:
        name += f"-{options.project.name}"
    output = options.output or ROOT / "data/runs/editing" / name.replace("/", "_")
    output.mkdir(parents=True)
    base = output / "base.mp4"
    if options.project:
        shutil.copy(options.project / "base.mp4", base)
    else:
        build_base(base)
    if options.project:
        shutil.copy(options.project / "brief.md", output / "brief.md")
        # The intro and conclusion cards travel with the project (bookends.py).
        if (options.project / "bookends").is_dir():
            shutil.copytree(options.project / "bookends", output / "bookends")
    else:
        (output / "brief.md").write_text(brief())
    if revision_request:
        (output / "revision-request.txt").write_text(revision_request)
    with_skills = options.variant == "skills"
    mascot = options.project / "mascot.png" if options.project else None
    image = IMAGE
    if saved and (saved / "runtime.json").is_file():
        runtime = json.loads((saved / "runtime.json").read_text())
        image = runtime.get("image_id", "")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            parser.error("the saved Docker image ID is invalid")
        if runtime.get("render_command") != RENDER:
            parser.error("the saved project uses different render settings")
    with Sandbox(
        base,
        SKILLS if with_skills else None,
        SKILLS_OUTPUT_LIMIT if with_skills else OUTPUT_LIMIT,
        image=image,
        mascot=mascot if mascot and mascot.exists() else None,
    ) as sandbox:
        (output / "runtime.json").write_text(
            json.dumps(
                {"image_id": sandbox.image_id(), "render_command": RENDER}, indent=2
            )
        )
        if options.revise_from or options.rerender_from:
            sandbox.restore_project(options.project / "project")
        trial = Trial(options.variant, sandbox, base, output)
        if options.rerender_from:
            errors = trial.final_errors()
            result = {
                "outcome": "rejected" if errors else "accepted",
                "errors": errors,
                "model_calls": 0,
                "estimated_dollars": 0,
            }
        else:
            result = run(
                trial,
                client,
                model,
                slow=aristote or bool(options.local),
                project=output,
                revision_request=revision_request,
            )
    if result["outcome"] == "accepted":
        import bookends

        image_id = json.loads((output / "runtime.json").read_text())["image_id"]
        if errors := bookends.add(output, image_id):
            result = {**result, "outcome": "rejected", "errors": errors}
    (output / "result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    print(f"Written to {output.resolve()}/", flush=True)
    if result["outcome"] != "accepted":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
