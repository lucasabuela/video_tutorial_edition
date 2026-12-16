"""Code records and checks the voice-over of a plan, then fits the picture to it.

The voice is made offline in a container. Each sound is transcribed by OpenAI, which
needs OPENAI_API_KEY whatever the model, and compared with its step.

Writes to OUTPUT_DIR the voice of each step, `base.mp4`, `brief.md` and, when the plan
has them, the intro and conclusion cards (`bookends.py`), ready for
`trial.py --project OUTPUT_DIR`.

Usage: uv run python experiments/editing_agent/voice.py VIDEO PLAN OUTPUT_DIR
[--still STILL_JSON]

`--still` gives the still passages that `plan.py` measured (its `still.json`); the
worker passes them. Without it, an ffmpeg pass over the whole recording finds them.
"""

import argparse
import difflib
import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

import backend_path  # noqa: F401  (before `backend`)
import bookends
from pydantic import ValidationError
from sandbox import Sandbox
from trial import (
    ARISTOTE_MODEL,
    HERE,
    ToolTrace,
    add_usage,
    call_model,
    call_provider,
    check_budget,
    event,
    make_client,
    media_duration,
    openai_client,
    request_options,
    save_usage,
)

from backend.plan.format import (
    STILL_PASSAGES,
    InvalidPlan,
    RecordingFacts,
    validate_plan,
)

IMAGE = "tutogen-editing-voice"
# Chosen on our own sounds: it writes nonsense for a badly said sentence, while
# gpt-transcribe guesses the right one. See docs/decisions/0011-terra-pilot.md.
TRANSCRIBER = "gpt-4o-transcribe"
MAX_SPELLINGS = 3  # the plan's, then two by the model
MIN_SIMILARITY = 0.75  # lower: words are missing; names are always misheard a little
# Seconds of silence around the voice of a step. The tail lets the viewer see the
# result of an action before the next one: 0.3 and 0.4 s felt rushed.
LEAD, TAIL = 0.6, 1.0
# Beyond, the picture is held instead. A visible speed-up looked hurried, hence 1.15.
MAX_SPEED, MIN_SPEED = 1.15, 0.75


class VoiceRejected(Exception):
    """The voice cannot say a step: the user has to write it differently."""

    def __init__(self, step: str) -> None:
        name = f"step {step}" if step.isdigit() else step
        super().__init__(f"{name} is not said clearly")
        self.step = step


def transcribe(client: Any, sound: Path) -> str:
    """Return what is heard. The expected text is never sent: it would be a hint."""
    heard = call_provider(
        client.audio.transcriptions.create,
        model=TRANSCRIBER,
        file=sound,
        language="fr",
        timeout=60,
    )
    return " ".join(heard.text.split())


def similarity(heard: str, step: dict[str, Any]) -> float:
    """Against both spellings, as the recogniser may write « sept zip » or « 7-Zip »."""

    def words(text: str) -> list[str]:
        return re.findall(r"\w+", text.lower())

    return max(
        difflib.SequenceMatcher(None, words(heard), words(step[field])).ratio()
        for field in ("narration", "spoken")
    )


class Speller:
    """Ask the model to spell a sentence the way the voice says it correctly."""

    def __init__(self, client: Any, model: str, output: Path) -> None:
        self.client, self.model, self.output = client, model, output
        self.tokens = {"input": 0, "cached": 0, "output": 0}
        self.calls = 0
        # One conversation that only grows, as `ResponsesClient` requires.
        self.messages: list[Any] = [
            {"role": "system", "content": (HERE / "prompts/voice.md").read_text()}
        ]

    def spell(self, step: dict[str, Any], tried: str, heard: str) -> str:
        request = f"Sentence: {step['narration']}\nTried: {tried}\nHeard: {heard}"
        self.messages.append({"role": "user", "content": request})
        check_budget(self.model, self.tokens, self.messages)
        response = call_model(
            self.client,
            model=self.model,
            messages=self.messages,
            tools=[],
            timeout=120,
            **request_options(self.model),
        )
        self.calls += 1
        add_usage(self.tokens, response)
        save_usage(self.output, "voice", self.model, self.tokens, self.calls)
        spelling = " ".join((response.choices[0].message.content or "").split())
        self.messages.append({"role": "assistant", "content": spelling})
        return spelling


def say(sandbox: Sandbox, texts: dict[str, str], output: Path, call: str) -> None:
    """Write `<name>.wav` for each text, in one call: the model is loaded once."""
    trace = ToolTrace("voice", call, "say")
    pairs = " ".join(
        f"voice/{name}.wav {shlex.quote(text)}" for name, text in texts.items()
    )
    # Loading takes about 12 s, then each sentence about 1.2 times its length.
    code, message = sandbox.bash(f"say {pairs}", timeout=120 + 30 * len(texts))
    trace.finish(f"exit code {code}")
    if code:
        raise RuntimeError(f"the voice could not be made: {message}")
    for name in texts:
        (output / f"{name}.wav").write_bytes(sandbox.read(f"/work/voice/{name}.wav"))


def record_step(
    name: str,
    step: dict[str, Any],
    output: Path,
    sandbox: Sandbox,
    transcriber: Any,
    speller: Speller,
) -> float:
    """Check the sound of a step, the intro or the conclusion, already said with
    its plan's text; say it again as the model spells it until it is heard
    correctly. Return its score."""
    sound = output / f"{name}.wav"
    text = step["spoken"]
    for attempt in range(1, MAX_SPELLINGS + 1):
        if attempt > 1:
            say(sandbox, {name: text}, output, f"{name}-{2 * attempt - 1}")
        trace = ToolTrace("voice", f"{name}-{2 * attempt}", "listen")
        heard = transcribe(transcriber, sound)
        score = similarity(heard, step)
        if score >= MIN_SIMILARITY:
            trace.finish("Accepted.")
            return score
        trace.finish("Rejected:")
        if attempt < MAX_SPELLINGS:
            # An empty answer is not worth a sound: keep the text of the plan.
            text = speller.spell(step, text, heard) or step["spoken"]
    raise VoiceRejected(name)


def record(
    plan: dict[str, Any],
    output: Path,
    client: Any,
    transcriber: Any,
    video: Path,
    model: str = ARISTOTE_MODEL,
) -> None:
    """Code says and checks each step; the model only helps with the rejected ones."""
    steps = plan["steps"]
    speller = Speller(client, model, output)
    save_usage(output, "voice", model, speller.tokens, 0)
    with Sandbox(video, image=IMAGE) as sandbox:
        code, message = sandbox.bash("command -v say && mkdir -p voice")
        if code:
            raise RuntimeError(f"rebuild the voice image: {message}")
        parts = {str(number): step for number, step in enumerate(steps, 1)}
        parts |= {name: plan[name] for name in bookends.parts(plan)}
        say(
            sandbox,
            {name: part["spoken"] for name, part in parts.items()},
            output,
            "all-1",
        )
        for number, step in enumerate(steps, 1):
            score = record_step(
                str(number), step, output, sandbox, transcriber, speller
            )
            event(
                "voice",
                f"Verified step {number}",
                similarity=round(score, 3),
                step=number,
                total=len(steps),
            )
        for name in bookends.parts(plan):
            score = record_step(name, plan[name], output, sandbox, transcriber, speller)
            event("voice", f"Verified {name}", similarity=round(score, 3))
    (output / "voice-verified.json").write_text(
        json.dumps(
            {"plan": plan, "model": model, "model_calls": speller.calls},
            ensure_ascii=False,
        )
    )
    event("voice", "Voice accepted", model_calls=speller.calls)


def video_size(video: Path) -> tuple[int, int]:
    """Width and height of the first video stream, as the brief must state them."""
    size = subprocess.run(
        [
            *("ffprobe", "-v", "error", "-select_streams", "v:0"),
            *("-show_entries", "stream=width,height", "-of", "csv=p=0:s=x"),
            str(video),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    width, height = map(int, size.strip().split("x"))
    return width, height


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
            # libx264 in yuv420p needs even dimensions; any recording may be odd.
            "scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1,"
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
    width, height = video_size(base)
    bookends.prepare(plan, output, width, height)
    titles = "titles-mascot.md" if mascot else "titles-plain.md"
    if mascot:
        shutil.copy(HERE / "assets/mascot.png", output)
    (output / "brief.md").write_text(
        (HERE / "prompts/brief-plan.md")
        .read_text()
        .format(
            titles=(HERE / "prompts" / titles)
            .read_text()
            .strip()
            .format(**title_sizes(height)),
            title=plan["title"],
            width=width,
            height=height,
            duration=media_duration(base),
            steps="\n".join(lines),
        )
    )


def title_sizes(height: int) -> dict[str, int]:
    """Mascot and bubble sizes in pixels, as a share of the video's height.

    Fixed pixels looked right on 720p but tiny on a 1652 px Retina recording.
    """
    return {
        "mascot_height": round(height * 0.3),
        "font": round(height * 0.04),
        "outline": max(3, round(height / 400)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", default=ARISTOTE_MODEL)
    parser.add_argument("--mascot", action="store_true", help="it says the titles")
    parser.add_argument(
        "--still", type=Path, help="still passages measured by plan.py (still.json)"
    )
    options = parser.parse_args()
    if options.still is None:
        from plan import still_passages

        still = still_passages(options.video)
    else:
        try:
            still = STILL_PASSAGES.validate_json(options.still.read_bytes())
        except ValidationError:
            raise SystemExit(f"Invalid still passages in {options.still}") from None

    # The API checked it already; this checks it again for a direct run.
    try:
        plan = validate_plan(
            json.loads(options.plan.read_text()),
            RecordingFacts(media_duration(options.video), still),
        ).as_data()
    except InvalidPlan as error:
        # The worker reads this event and reports `invalid_scenario`.
        event("voice", "Invalid plan")
        raise SystemExit(
            "Invalid plan:\n- " + "\n- ".join(map(str, error.errors))
        ) from None
    options.output.mkdir(parents=True, exist_ok=True)
    names = [str(i) for i in range(1, len(plan["steps"]) + 1)]
    sounds = [options.output / f"{name}.wav" for name in names + bookends.parts(plan)]
    verified = options.output / "voice-verified.json"
    if (
        verified.exists()
        and json.loads(verified.read_text()).get("plan") == plan
        and all(sound.exists() for sound in sounds)
    ):
        print("Voice already recorded: delete the .wav files to make it again.")
    else:
        client = make_client(options.model)
        transcriber, _ = openai_client()
        try:
            record(
                plan,
                options.output,
                client,
                transcriber,
                options.video,
                options.model,
            )
        except VoiceRejected as error:
            name = f"step {error.step}" if error.step.isdigit() else error.step
            event("voice", f"Rejected {name}")
            raise SystemExit(str(error)) from error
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
