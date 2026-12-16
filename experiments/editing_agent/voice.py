"""Code records and checks the voice-over of a plan, then fits the picture to it.

The voice is made offline in a container. Each sound is transcribed, whatever the
model, by OpenAI if OPENAI_API_KEY targets OpenAI, otherwise by Whisper through
Hugging Face with HF_TOKEN, otherwise by local Whisper in the voice container.

Writes to OUTPUT_DIR the voice of each step, `base.mp4` and `brief.md`, ready for
`trial.py --project OUTPUT_DIR`.

Usage: uv run python experiments/editing_agent/voice.py VIDEO PLAN OUTPUT_DIR
"""

import argparse
import base64
import difflib
import json
import os
import re
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from dotenv import dotenv_values
from sandbox import Sandbox
from trial import (
    ARISTOTE_MODEL,
    HERE,
    OPENAI_URL,
    ROOT,
    ToolTrace,
    add_usage,
    call_model,
    call_provider,
    check_budget,
    connection_reason,
    event,
    make_client,
    media_duration,
    openai_client,
    request_options,
    save_usage,
)

IMAGE = "tutogen-editing-voice"
# Chosen on our own sounds: it writes nonsense for a badly said sentence, while
# gpt-transcribe guesses the right one. See docs/decisions/0011-terra-pilot.md.
TRANSCRIBER = "gpt-4o-transcribe"
# Without an OpenAI key: OpenAI's open model, through Hugging Face.
HF_TRANSCRIBER = "openai/whisper-large-v3"
HF_URL = "https://router.huggingface.co/hf-inference/models/"
HF_ATTEMPTS = 4  # about 30 s in all: a model can answer 503 while it loads
MAX_SPELLINGS = 3  # the plan's, then two by the model
MIN_SIMILARITY = 0.75  # lower: words are missing; names are always misheard a little
LEAD, TAIL = 0.3, 0.4  # seconds of silence around the voice of a step
MAX_SPEED, MIN_SPEED = 1.5, 0.75  # beyond, the picture is held instead


class VoiceRejected(Exception):
    """The voice cannot say a step: the user has to write it differently."""

    def __init__(self, step: int) -> None:
        super().__init__(f"step {step} is not said clearly")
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


class HuggingFaceTranscriber:
    """Hugging Face's Whisper, with the interface of OpenAI's `client.audio`.

    The model requested is ignored: it names OpenAI's, absent from Hugging Face.
    """

    def __init__(self, token: str) -> None:
        self.token = token
        self.audio = SimpleNamespace(transcriptions=SimpleNamespace(create=self.create))

    def create(
        self, *, model: str, file: Path, language: str, timeout: float
    ) -> SimpleNamespace:
        body = {
            "inputs": base64.b64encode(file.read_bytes()).decode(),
            "parameters": {"generation_parameters": {"language": language}},
        }
        request = urllib.request.Request(
            HF_URL + HF_TRANSCRIBER,
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        for attempt in range(1, HF_ATTEMPTS + 1):
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    return SimpleNamespace(text=json.load(response)["text"])
            except urllib.error.HTTPError as error:
                retry = error.code == 429 or error.code >= 500
                if not retry or attempt == HF_ATTEMPTS:
                    event("provider", "request_failed", status=error.code)
                    raise
            except (urllib.error.URLError, TimeoutError) as error:
                if attempt == HF_ATTEMPTS:
                    reason = connection_reason(error)
                    event("provider", "connection_failed", reason=reason)
                    raise
            time.sleep(2**attempt)
        raise AssertionError("unreachable")


class LocalSandboxTranscriber:
    """Offline Whisper inside the voice sandbox container."""

    def __init__(self, sandbox: Sandbox) -> None:
        self.sandbox = sandbox
        self.audio = SimpleNamespace(transcriptions=SimpleNamespace(create=self.create))

    def create(
        self, *, model: str, file: Path, language: str, timeout: float
    ) -> SimpleNamespace:
        remote = f"/work/voice/{file.name}"
        code, text = self.sandbox.bash(
            f"listen {shlex.quote(remote)}", timeout=int(timeout)
        )
        if code:
            raise RuntimeError(f"local transcription failed: {text}")
        return SimpleNamespace(text=text.strip())


def make_transcriber(sandbox: Sandbox | None = None) -> Any:
    """OpenAI if OPENAI_API_KEY targets OpenAI, else HF_TOKEN, else local Whisper."""
    settings = {**dotenv_values(ROOT / ".env"), **os.environ}
    base_url = (settings.get("OPENAI_BASE_URL") or "").strip().rstrip("/") or OPENAI_URL
    if settings.get("OPENAI_API_KEY") and base_url == OPENAI_URL:
        client, _ = openai_client()
        return client
    if token := settings.get("HF_TOKEN"):
        return HuggingFaceTranscriber(token)
    if sandbox is not None:
        return LocalSandboxTranscriber(sandbox)
    raise SystemExit("Set OPENAI_API_KEY or HF_TOKEN in .env, at the repository root.")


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


def record_step(
    number: int,
    step: dict[str, Any],
    output: Path,
    sandbox: Sandbox,
    transcriber: Any,
    speller: Speller,
) -> float:
    """Write the sound of a step once it is heard correctly. Return its score."""
    sound = output / f"{number}.wav"
    text = step["spoken"]
    for attempt in range(1, MAX_SPELLINGS + 1):
        trace = ToolTrace("voice", f"{number}-{2 * attempt - 1}", "say")
        code, message = sandbox.bash(f"say voice/{number}.wav {shlex.quote(text)}")
        trace.finish(f"exit code {code}")
        if code:
            raise RuntimeError(f"the voice could not be made: {message}")
        sound.write_bytes(sandbox.read(f"/work/voice/{number}.wav"))

        trace = ToolTrace("voice", f"{number}-{2 * attempt}", "listen")
        heard = transcribe(transcriber, sound)
        score = similarity(heard, step)
        if score >= MIN_SIMILARITY:
            trace.finish("Accepted.")
            return score
        trace.finish("Rejected:")
        if attempt < MAX_SPELLINGS:
            # An empty answer is not worth a sound: keep the text of the plan.
            text = speller.spell(step, text, heard) or step["spoken"]
    raise VoiceRejected(number)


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
        active_transcriber = (
            transcriber if transcriber is not None else make_transcriber(sandbox)
        )
        check = (
            "command -v say && command -v listen && mkdir -p voice"
            if isinstance(active_transcriber, LocalSandboxTranscriber)
            else "command -v say && mkdir -p voice"
        )
        code, message = sandbox.bash(check)
        if code:
            raise RuntimeError(f"rebuild the voice image: {message}")
        for number, step in enumerate(steps, 1):
            score = record_step(
                number, step, output, sandbox, active_transcriber, speller
            )
            event(
                "voice",
                f"Verified step {number}",
                similarity=round(score, 3),
                step=number,
                total=len(steps),
            )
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
    titles = "titles-mascot.md" if mascot else "titles-plain.md"
    if mascot:
        shutil.copy(HERE / "assets/mascot.png", output)
    (output / "brief.md").write_text(
        (HERE / "prompts/brief-plan.md")
        .read_text()
        .format(
            titles=(HERE / "prompts" / titles).read_text().strip(),
            title=plan["title"],
            width=width,
            height=height,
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
        try:
            record(
                plan,
                options.output,
                client,
                None,
                options.video,
                options.model,
            )
        except VoiceRejected as error:
            event("voice", f"Rejected step {error.step}")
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
