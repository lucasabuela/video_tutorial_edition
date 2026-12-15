"""The "templates" variant: code writes the HTML from the values the model chooses."""

import html
import json
from typing import Any

WIDTH, HEIGHT = 1280, 696
MAX_SCALE = 2.5
RAMP = 0.6  # seconds to zoom in, and to zoom out

_number = {"type": "number"}
EDIT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "titles": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start": _number,
                    "duration": _number,
                    "text": {"type": "string"},
                    "position": {
                        "type": "string",
                        "enum": [
                            "top-left",
                            "top-right",
                            "bottom-left",
                            "bottom-right",
                        ],
                    },
                },
                "required": ["start", "duration", "text", "position"],
            },
        },
        "zooms": {
            "type": "array",
            "items": {
                "type": "object",
                "description": (
                    f"Zoom on a rectangle, in pixels of the {WIDTH}x{HEIGHT} video, "
                    f"from start to end (including {RAMP} s to move in and out)."
                ),
                "properties": {
                    key: _number
                    for key in ("start", "end", "x", "y", "width", "height")
                },
                "required": ["start", "end", "x", "y", "width", "height"],
            },
        },
    },
    "required": ["titles", "zooms"],
}


def edit_errors(edit: dict[str, Any], duration: float) -> list[str]:
    """The model's values are checked before any HTML is written."""
    errors = []
    try:
        for i, title in enumerate(edit["titles"], start=1):
            start, length = float(title["start"]), float(title["duration"])
            if not (start >= 0 and length >= 1 and start + length <= duration):
                errors.append(f"title {i}: must last 1 s or more, inside the video")
            if not 0 < len(str(title["text"])) <= 50:
                errors.append(f"title {i}: the text must have 1 to 50 characters")
            if "-" not in title["position"]:
                errors.append(f"title {i}: unknown position")
        zooms = sorted(edit["zooms"], key=lambda zoom: float(zoom["start"]))
        previous_end = 0.0
        for i, zoom in enumerate(zooms, start=1):
            start, end = float(zoom["start"]), float(zoom["end"])
            x, y, w, h = (float(zoom[key]) for key in ("x", "y", "width", "height"))
            if not (previous_end <= start and start + 2 * RAMP < end <= duration):
                errors.append(
                    f"zoom {i}: must last over {2 * RAMP} s, inside the video, "
                    "without overlapping another zoom"
                )
            if not (x >= 0 and y >= 0 and w > 0 and h > 0):
                errors.append(f"zoom {i}: the rectangle is empty or negative")
            elif x + w > WIDTH or y + h > HEIGHT:
                errors.append(
                    f"zoom {i}: the rectangle leaves the {WIDTH}x{HEIGHT} image"
                )
            previous_end = end
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        return [f"malformed edit: {type(error).__name__}: {error}"]
    return errors


def render_html(edit: dict[str, Any], duration: float) -> str:
    clips, tweens = [], []
    for i, title in enumerate(edit["titles"], start=1):
        start, length = float(title["start"]), float(title["duration"])
        vertical, horizontal = title["position"].split("-")
        clips.append(
            f'<div id="title-{i}" class="clip title" data-start="{start}" '
            f'data-duration="{length}" data-track-index="{i}" '
            f'style="{vertical}:40px;{horizontal}:40px">'
            f'<span id="title-{i}-text">{html.escape(str(title["text"]))}</span></div>'
        )
        target = f"#title-{i}-text"
        tweens += [
            f'tl.fromTo("{target}",{{opacity:0,y:16}},'
            f'{{opacity:1,y:0,duration:0.3,ease:"power2.out"}},{start});',
            f'tl.to("{target}",{{opacity:0,duration:0.25}},{start + length - 0.3});',
        ]
    for zoom in edit["zooms"]:
        start, end = float(zoom["start"]), float(zoom["end"])
        x, y, w, h = (float(zoom[key]) for key in ("x", "y", "width", "height"))
        scale = max(1.0, min(WIDTH / w, HEIGHT / h, MAX_SCALE))
        # Centre the rectangle without showing anything outside the video.
        left = min(0.0, max(WIDTH * (1 - scale), WIDTH / 2 - (x + w / 2) * scale))
        top = min(0.0, max(HEIGHT * (1 - scale), HEIGHT / 2 - (y + h / 2) * scale))
        inside = {"scale": scale, "x": left, "y": top}
        outside = {"scale": 1, "x": 0, "y": 0}
        for state, at in ((inside, start), (outside, end - RAMP)):
            options = json.dumps({**state, "duration": RAMP, "ease": "power2.inOut"})
            tweens.append(f'tl.to("#stage",{options},{at});')
    return PAGE.format(
        duration=duration,
        width=WIDTH,
        height=HEIGHT,
        clips="\n      ".join(clips),
        tweens="\n      ".join(tweens),
    )


PAGE = """<!doctype html>
<html lang="fr">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={width}, height={height}" />
    <script src="assets/gsap.min.js"></script>
    <style>
      body {{ margin: 0; }}
      #root {{
        position: relative; overflow: hidden; width: {width}px; height: {height}px;
      }}
      #stage {{ position: absolute; inset: 0; transform-origin: 0 0; }}
      #base {{ position: absolute; inset: 0; width: 100%; height: 100%; }}
      .title {{ position: absolute; z-index: 2; }}
      .title span {{
        display: inline-block; padding: 14px 24px; border-radius: 10px;
        background: #12263f; color: #fff; font: 600 34px "Inter", sans-serif;
      }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{duration}"
         data-width="{width}" data-height="{height}">
      <div id="stage">
        <video id="base" src="assets/base.mp4" data-start="0" data-duration="{duration}"
               data-track-index="0" data-has-audio="true" playsinline></video>
      </div>
      {clips}
    </div>
    <script>
      window.__timelines = window.__timelines || {{}};
      const tl = gsap.timeline({{ paused: true }});
      {tweens}
      window.__timelines.main = tl;
    </script>
  </body>
</html>
"""
