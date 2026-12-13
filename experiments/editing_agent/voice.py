"""A model records the voice-over of a plan, then code fits the picture to it.

Writes to OUTPUT_DIR the voice of each step, `base.mp4` and `brief.md`, ready for
`trial.py --project OUTPUT_DIR`. The voice image includes the speech verifier.

Usage: uv run python experiments/editing_agent/voice.py VIDEO PLAN OUTPUT_DIR
"""

import argparse
import difflib
import hashlib
import json
import math
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

from sandbox import Sandbox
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

IMAGE = "tutogen-editing-voice"
WHISPER = "/opt/whisper/model.bin"
MAX_CALLS = 40
# Whisper always encodes 30 s, whatever the sound lasts, which is most of its time.
# This keeps just enough 20 ms positions for the sentence, and some silence.
WINDOW_PER_SECOND, WINDOW_STEP, MIN_WINDOW, FULL_WINDOW = 50, 64, 384, 1500
WINDOW_MARGIN = 1.5  # seconds
MIN_SIMILARITY = 0.75  # lower: words are missing; names are always misheard a little
LEAD, TAIL = 0.3, 0.4  # seconds of silence around the voice of a step
MAX_SPEED, MIN_SPEED = 1.5, 0.75  # beyond, the picture is held instead

TOOLS = [
    tool("bash", "Run a command in /work. 240 s at most.", command={"type": "string"}),
    tool(
        "listen",
        "Transcribe a sound file of the container.",
        path={"type": "string"},
    ),
    tool("submit", "Hand in voice/1.wav, voice/2.wav… Errors are returned to you."),
]


def audio_window(duration: float) -> int:
    """Return the `--audio-ctx` for a sound; 0 is Whisper's full 30 s window."""
    needed = math.ceil((duration + WINDOW_MARGIN) * WINDOW_PER_SECOND / WINDOW_STEP)
    window = max(needed * WINDOW_STEP, MIN_WINDOW)
    return window if window < FULL_WINDOW else 0


class Listener:
    """Transcribe inside the offline voice container, once per distinct sound."""

    def __init__(self, sandbox: Sandbox) -> None:
        self.sandbox = sandbox
        self.heard: dict[tuple[str, bool], str] = {}

    def hear(self, sound: str, full: bool = False) -> str:
        # The content, not the path: the model may have recorded the file again.
        key = (hashlib.sha256(self.sandbox.read(sound)).hexdigest(), full)
        if key not in self.heard:
            self.heard[key] = self._transcribe(sound, full)
        return self.heard[key]

    def check(self, sound: str, step: dict[str, Any]) -> tuple[str, float]:
        """Return what was heard and its score, with a full window before rejecting.

        A short window is faster but sometimes repeats the last sentence.
        """
        heard = self.hear(sound)
        score = similarity(heard, step)
        if score < MIN_SIMILARITY:
            heard = self.hear(sound, full=True)
            score = similarity(heard, step)
        return heard, score

    def _transcribe(self, sound: str, full: bool) -> str:
        path = shlex.quote(sound)
        window = 0
        if not full:
            code, text = self.sandbox.bash(
                f"ffprobe -v error -show_entries format=duration -of csv=p=0 {path}"
            )
            if code:
                raise RuntimeError("the speech verifier could not read the audio")
            window = audio_window(float(text))
        code, text = self.sandbox.bash(
            "ready=$(mktemp /tmp/tutogen-asr.XXXXXX.wav) && "
            """trap 'rm -f "$ready"' EXIT && """
            f'ffmpeg -v error -y -i {path} -ar 16000 -ac 1 "$ready" && '
            f"whisper-cli -l fr -nt -np -ac {window} -m {WHISPER} "
            '-f "$ready" 2>/dev/null'
        )
        if code:
            raise RuntimeError("the speech verifier could not read the audio")
        return " ".join(text.split())


def similarity(heard: str, step: dict[str, Any]) -> float:
    """Against both spellings, as the recogniser may write « sept zip » or « 7-Zip »."""

    def words(text: str) -> list[str]:
        return re.findall(r"\w+", text.lower())

    return max(
        difflib.SequenceMatcher(None, words(heard), words(step[field])).ratio()
        for field in ("narration", "spoken")
    )


def record(
    plan: dict[str, Any],
    output: Path,
    client: Any,
    video: Path,
    model: str = ARISTOTE_MODEL,
) -> None:
    steps = plan["steps"]
    request = "\n".join(
        f"Step {i}. Shown: {step['narration']}\n  Suggested: {step['spoken']}"
        for i, step in enumerate(steps, 1)
    )
    messages: list[Any] = [
        {"role": "system", "content": (HERE / "prompts/voice.md").read_text()},
        {"role": "user", "content": request},
    ]

    def fetch(sandbox: Sandbox, path: str, name: str) -> Path:
        local = output / name
        local.write_bytes(sandbox.read(path))
        return local

    with Sandbox(video, image=IMAGE) as sandbox:
        code, _ = sandbox.bash(
            f"command -v whisper-cli && test -r {WHISPER} && mkdir -p voice"
        )
        if code:
            raise RuntimeError("rebuild the voice image to install its speech verifier")
        listener = Listener(sandbox)
        tokens = {"input": 0, "cached": 0, "output": 0}
        for number in range(1, MAX_CALLS + 1):
            check_budget(model, tokens, messages)
            event("voice", f"Model call {number}")
            response = call_model(
                client,
                model=model,
                messages=messages,
                tools=TOOLS,
                timeout=600,
                **request_options(model),
            )
            add_usage(tokens, response)
            save_usage(output, "voice", model, tokens, number)
            reply = response.choices[0].message
            messages.append(reply.model_dump(exclude_none=True))
            if not reply.tool_calls:
                messages.append({"role": "user", "content": "Use a tool, or submit."})
                continue
            for index, call in enumerate(reply.tool_calls, 1):
                trace = ToolTrace("voice", f"{number}-{index}", call.function.name)
                try:
                    args = json.loads(call.function.arguments or "{}")
                    if call.function.name == "bash":
                        code, text = sandbox.bash(str(args["command"]))
                        text = f"exit code {code}\n{text}"
                    elif call.function.name == "listen":
                        text = f"Heard: {listener.hear(str(args['path']))}"
                    else:
                        errors = []
                        for i, step in enumerate(steps, 1):
                            voice_path = f"/work/voice/{i}.wav"
                            fetch(sandbox, voice_path, f"{i}.wav")
                            heard, score = listener.check(voice_path, step)
                            event(
                                "voice",
                                f"Verified step {i}",
                                similarity=round(score, 3),
                                step=i,
                                total=len(steps),
                            )
                            if score < MIN_SIMILARITY:
                                errors.append(f"step {i}: heard « {heard} »")
                        if not errors:
                            (output / "voice-history.json").write_text(
                                json.dumps(messages, ensure_ascii=False, indent=1)
                            )
                            (output / "voice-verified.json").write_text(
                                json.dumps(
                                    {
                                        "plan": plan,
                                        "model": model,
                                        "model_calls": number,
                                    },
                                    ensure_ascii=False,
                                )
                            )
                            event("voice", "Voice accepted", model_calls=number)
                            trace.finish("Accepted.")
                            return
                        text = "Rejected:\n- " + "\n- ".join(errors)
                except Exception as error:  # a wrong call must not end the recording
                    text = f"Error: {type(error).__name__}: {error}"
                trace.finish(text)
                messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": text}
                )
    raise SystemExit("No accepted voice: call limit reached.")


def build(plan: dict[str, Any], output: Path, video: Path, mascot: bool) -> None:
    """Cut, pace and join the steps. The voice decides the length of each one."""
    inputs = ["-i", str(video)]
    filters, joined, lines, offset = [], "", [], 0.0
    for i, step in enumerate(plan["steps"], 1):
        voice = media_duration(output / f"{i}.wav")
        length = step["end"] - step["start"]
        needed = LEAD + voice + TAIL
        speed = min(max(length / needed, MIN_SPEED), MAX_SPEED)
        total = round(max(needed, length / speed) * 30) / 30  # whole frames
        hold = max(0.0, total - length / speed)
        inputs += ["-i", str(output / f"{i}.wav")]
        filters.append(
            f"[0:v]trim={step['start']}:{step['end']},"
            f"setpts=(PTS-STARTPTS)/{speed:.5f},fps=30,"
            # The voice explains first, on the still first frame; then it moves.
            f"tpad=start_mode=clone:start_duration={hold:.4f}:"
            f"stop_mode=clone:stop_duration=1,trim=duration={total:.5f},"
            f"setpts=PTS-STARTPTS[v{i}];"
            f"[{i}:a]aresample=48000,adelay={int(LEAD * 1000)},apad,"
            f"atrim=duration={total:.5f}[a{i}]"
        )
        joined += f"[v{i}][a{i}]"
        zoom = f" | zoom on: {step['zoom']}" if step["zoom"] else ""
        lines.append(
            f"- {offset:.1f}-{offset + total:.1f} s | title: {step['title']}{zoom}\n"
            f"  voice, {offset + LEAD:.1f}-{offset + LEAD + voice:.1f} s: "
            f"{step['narration']}"
        )
        print(
            f"step {i}: {length:.1f} s, voice {voice:.1f} s, "
            f"speed {speed:.2f}, held {hold:.1f} s -> {total:.1f} s"
        )
        offset += total
    graph = ";".join(filters) + f";{joined}concat=n={len(plan['steps'])}:v=1:a=1[v][a]"
    base = output / "base.mp4"
    subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", graph),
            *("-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "16"),
            *("-pix_fmt", "yuv420p", "-g", "30", "-c:a", "aac", "-b:a", "192k"),
            *("-movflags", "+faststart", str(base)),
        ],
        check=True,
    )
    titles = "titles-mascot.md" if mascot else "titles-plain.md"
    if mascot:
        shutil.copy(HERE / "assets/mascot.png", output)
    (output / "brief.md").write_text(
        (HERE / "prompts/brief-plan.md")
        .read_text()
        .format(
            titles=(HERE / "prompts" / titles).read_text().strip(),
            title=plan["title"],
            duration=media_duration(base),
            steps="\n".join(lines),
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", default=ARISTOTE_MODEL)
    parser.add_argument("--mascot", action="store_true", help="it says the titles")
    options = parser.parse_args()
    from plan import still_passages, validate_plan

    plan = json.loads(options.plan.read_text())
    errors = validate_plan(
        plan, media_duration(options.video), still_passages(options.video)
    )
    if errors:
        raise SystemExit("Invalid plan:\n- " + "\n- ".join(errors))
    options.output.mkdir(parents=True, exist_ok=True)
    sounds = [options.output / f"{i}.wav" for i in range(1, len(plan["steps"]) + 1)]
    verified = options.output / "voice-verified.json"
    if (
        verified.exists()
        and json.loads(verified.read_text()).get("plan") == plan
        and all(sound.exists() for sound in sounds)
    ):
        print("Voice already recorded: delete the .wav files to make it again.")
    else:
        client = make_client(options.model)
        record(plan, options.output, client, options.video, options.model)
    (options.output / "plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2)
    )
    event("voice", "Building paced base video")
    build(plan, options.output, options.video, options.mascot)
    if (options.output / "voice-result.json").exists():
        shutil.copy(
            options.output / "voice-result.json", options.output / "result.json"
        )


if __name__ == "__main__":
    main()
