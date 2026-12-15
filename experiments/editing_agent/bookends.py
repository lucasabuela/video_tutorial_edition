"""The intro and the conclusion cards: code draws them from the plan, never the model.

The CentraleSupélec mascot speaks in a bubble, with the logo in a corner (design C,
see docs/decisions/0014-intro-and-conclusion.md). The intro shows the video's title
and its goal; the conclusion lists the step titles, so that it cannot claim anything
the steps do not show.

- `prepare`, called by voice.py, writes `bookends/` next to the voice: one
  HyperFrames project per card, its sound and its length. Copied with each trial,
  it makes the cards part of the saved project.
- `add`, called by trial.py once the body is accepted, renders the cards with the
  body's image and render command, then joins card, body and card with the pinned
  ffmpeg of that image. No model, and nothing that depends on the clock.
"""

import html
import json
import math
import shlex
import shutil
from pathlib import Path
from typing import Any

from sandbox import Sandbox
from trial import HERE, RENDER, RENDER_SECONDS, event, media_duration

DIRECTORY = "bookends"
NAMES = ("intro", "outro")
FPS = 30
LEAD = 0.9  # seconds: the mascot and its bubble arrive, then the voice starts
TAIL = 1.2  # seconds after the voice, before the next part
MIN_SECONDS = 4.0
FADE = 0.5  # seconds: each card fades in or out next to the body
# The cards are drawn on this stage, then scaled to fit the video.
STAGE_WIDTH, STAGE_HEIGHT = 1280, 720
CONCLUSION_HEADING = "Bravo, c\u2019est fait !"  # shown to users: French


def parts(plan: dict[str, Any]) -> list[str]:
    """The cards that the plan asks for, in order."""
    return [name for name in NAMES if name in plan]


def shown(text: str) -> str:
    """Escape the plan's text, and never break a word such as « 7-Zip » at its
    hyphen."""
    return " ".join(
        f'<span class="nobreak">{word}</span>' if "-" in word else word
        for word in html.escape(text).split()
    )


def card_seconds(voice: float) -> float:
    """The length of a card, in whole frames."""
    return max(MIN_SECONDS, math.ceil((LEAD + voice + TAIL) * FPS) / FPS)


def prepare(plan: dict[str, Any], output: Path, width: int, height: int) -> None:
    """Write the cards' projects from the plan and the recorded `intro.wav`."""
    folder = output / DIRECTORY
    if folder.exists():
        shutil.rmtree(folder)
    names = parts(plan)
    if not names:
        return
    seconds = {}
    for name in names:
        project = folder / name
        (project / "assets").mkdir(parents=True)
        shutil.copy(HERE / "assets/mascot.png", project / "assets/mascot.png")
        shutil.copy(
            HERE / "assets/centralesupelec-logo.png", project / "assets/logo.png"
        )
        shutil.copy(output / f"{name}.wav", folder / f"{name}.wav")
        voice = media_duration(folder / f"{name}.wav")
        seconds[name] = card_seconds(voice)
        page = card_html(name, plan, width, height, seconds[name], voice)
        (project / "index.html").write_text(page)
    (folder / "bookends.json").write_text(
        json.dumps({"lead": LEAD, "seconds": seconds}, indent=2)
    )


def card_html(
    name: str,
    plan: dict[str, Any],
    width: int,
    height: int,
    seconds: float,
    voice: float,
) -> str:
    """A HyperFrames composition: one paused GSAP timeline, no clock, no network."""
    scale = min(width / STAGE_WIDTH, height / STAGE_HEIGHT)
    left = (width - STAGE_WIDTH * scale) / 2
    top = (height - STAGE_HEIGHT * scale) / 2
    if name == "intro":
        words = (
            f"<h1>{shown(plan['title'])}</h1>"
            f'<p class="goal">{shown(plan["intro"]["narration"])}</p>'
        )
        reveal = ""
    else:
        titles = [step["title"] for step in plan["steps"]]
        columns = 1 if len(titles) <= 4 else 2
        rows = math.ceil(len(titles) / columns)
        # 340 px of list: smaller text when there are many steps.
        size = max(15, min(25, (340 / rows - 10) / 1.3))
        items = "".join(f'<li class="item">{shown(title)}</li>' for title in titles)
        words = (
            f"<h1>{CONCLUSION_HEADING}</h1>"
            f'<ul style="columns:{columns};font-size:{size:.1f}px">{items}</ul>'
        )
        # The steps appear one by one while the voice sums them up.
        stagger = min(0.35, max(0.1, voice / max(1, len(titles))))
        reveal = (
            "tl.fromTo('.item',{opacity:0,y:8},{opacity:1,y:0,duration:.4,"
            f"ease:'sine.out',stagger:{stagger:.3f}}},{LEAD:.2f});"
        )
    # The intro fades out into the body; the conclusion fades in from it.
    fade = (
        f"tl.to('#stage',{{opacity:0,duration:{FADE},ease:'sine.in'}},"
        f"{seconds - FADE:.3f});"
        if name == "intro"
        else f"tl.fromTo('#stage',{{opacity:0}},{{opacity:1,duration:{FADE},"
        "ease:'sine.out'},0);"
    )
    css = (HERE / "assets/card.css").read_text()
    size = f"width:{width}px;height:{height}px"
    place = f"left:{left:.2f}px;top:{top:.2f}px;transform:scale({scale:.5f})"
    timing = f'data-start="0" data-duration="{seconds:.6f}"'
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><style>
{css}</style></head><body>
<div id="main" style="{size}" data-composition-id="main" {timing}
 data-width="{width}" data-height="{height}">
<div id="stage" class="clip" {timing}>
<div class="ring ring1"></div><div class="ring ring2"></div>
<div id="card" style="{place}">
<img id="logo" src="assets/logo.png" alt="">
<img id="mascot" src="assets/mascot.png" alt="">
<div id="place"><div id="bubble">{words}</div></div>
</div></div></div>
<script src="assets/gsap.min.js"></script><script>
const tl=gsap.timeline({{paused:true}});
tl.fromTo('#mascot',{{x:-60,opacity:0}},
  {{x:0,opacity:1,duration:.5,ease:'sine.out'}},.1)
  .fromTo('#bubble',{{scale:.6,opacity:0}},
  {{scale:1,opacity:1,duration:.5,ease:'back.out(1.4)'}},.35)
  .fromTo('#logo',{{opacity:0}},{{opacity:1,duration:.5,ease:'sine.out'}},.3);
{reveal}
{fade}
window.__timelines=window.__timelines||{{}};window.__timelines['main']=tl;
</script></body></html>
"""


def add(output: Path, image: str) -> list[str]:
    """Join the cards and the accepted body into `final.mp4`. Return the errors."""
    folder = output / DIRECTORY
    if not (folder / "bookends.json").is_file():
        return []
    from voice import video_size

    timing = json.loads((folder / "bookends.json").read_text())
    seconds: dict[str, float] = timing["seconds"]
    body = output / "body.mp4"
    (output / "final.mp4").replace(body)
    width, height = video_size(body)
    event("rendering", "Rendering the intro and the conclusion")
    # The body is mounted where a project's video always is: read-only.
    with Sandbox(body, image=image) as sandbox:
        sandbox.restore_project(folder)
        for name in seconds:
            code, text = sandbox.bash(
                f"cp assets/gsap.min.js {name}/assets/ && cd {name} && "
                f"{RENDER} -o /tmp/{name}.mp4",
                timeout=RENDER_SECONDS,
            )
            if code:
                return [f"the {name} card could not be rendered: {text[-3000:]}"]
        code, text = sandbox.bash(
            join_command(seconds, timing["lead"], media_duration(body), width, height),
            timeout=RENDER_SECONDS,
        )
        if code:
            return [f"the intro and conclusion could not be joined: {text[-3000:]}"]
        (output / "final.mp4").write_bytes(sandbox.read("/tmp/final.mp4"))
    body.unlink()
    return []


def join_command(
    seconds: dict[str, float], lead: float, body: float, width: int, height: int
) -> str:
    """ffmpeg in the sandbox: card, body and card, each with its own sound."""
    order = [name for name in NAMES if name == "intro" and name in seconds]
    order += ["body"] + [name for name in NAMES if name == "outro" and name in seconds]
    inputs: list[str] = []
    filters, joined = [], ""
    picture = f"fps={FPS},scale={width}:{height},setsar=1,format=yuv420p"
    sound = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    for index, name in enumerate(order):
        if name == "body":
            video = audio = len(inputs) // 2
            inputs += ["-i", "assets/base.mp4"]
            length, delay = body, ""
        else:
            video = len(inputs) // 2
            audio = video + 1
            inputs += ["-i", f"/tmp/{name}.mp4", "-i", f"{name}.wav"]
            length, delay = seconds[name], f",adelay={round(lead * 1000)}:all=1"
        filters.append(f"[{video}:v]{picture},trim=duration={length:.6f}[v{index}]")
        # Every part's sound lasts exactly as long as its picture: no drift.
        filters.append(
            f"[{audio}:a]{sound}{delay},apad,atrim=duration={length:.6f}[a{index}]"
        )
        joined += f"[v{index}][a{index}]"
    graph = ";".join(filters) + f";{joined}concat=n={len(order)}:v=1:a=1[v][a]"
    command = [
        *("ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", graph),
        *("-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "18"),
        *("-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"),
        # No date or encoder version in the file: the same inputs give the same file.
        *("-map_metadata", "-1", "-fflags", "+bitexact"),
        *("-flags:v", "+bitexact", "-flags:a", "+bitexact"),
        *("-movflags", "+faststart", "/tmp/final.mp4"),
    ]
    return shlex.join(command)
