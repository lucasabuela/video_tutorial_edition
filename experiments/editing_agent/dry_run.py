"""A scripted stand-in for the model: exercises the whole trial without any API call.

Each script starts with a mistake, to check that it is refused.
"""

import json
from types import SimpleNamespace
from typing import Any

from templates import render_html

GOOD: dict[str, Any] = {
    "titles": [
        {
            "start": 0.3,
            "duration": 3,
            "text": "Afficher le graphique",
            "position": "bottom-right",
        },
        {
            "start": 13.8,
            "duration": 3,
            "text": "Choisir les axes",
            "position": "bottom-right",
        },
        {
            "start": 27.0,
            "duration": 3,
            "text": "Personnaliser la courbe",
            "position": "bottom-right",
        },
    ],
    "zooms": [
        {"start": 19, "end": 26.4, "x": 410, "y": 130, "width": 460, "height": 360}
    ],
}


def script(variant: str, duration: float) -> list[tuple[str, dict[str, Any]]]:
    if variant == "templates":
        outside = {**GOOD, "zooms": [{**GOOD["zooms"][0], "x": 1200}]}
        return [
            ("view_video", {"time": 21}),
            ("submit", {"edit": outside}),
            ("preview", {"edit": GOOD, "times": [1.5, 22]}),
            ("submit", {"edit": GOOD}),
        ]
    page = render_html(GOOD, duration)
    broken = page.replace('<script src="assets/gsap.min.js"></script>', "")
    look = "hyperframes snapshot --at 1.5,22 --no-end -o /tmp/snap; ls /tmp/snap"
    return [
        ("bash", {"command": f"cat > index.html <<'EOF'\n{broken}\nEOF"}),
        ("submit", {}),
        ("bash", {"command": f"cat > index.html <<'EOF'\n{page}\nEOF"}),
        ("bash", {"command": look}),
        ("view_image", {"path": "/tmp/snap/frame-01-at-22s.png"}),
        ("submit", {}),
    ]


class ScriptedClient:
    def __init__(self, variant: str, duration: float) -> None:
        self.script = iter(script(variant, duration))
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **_: Any) -> Any:
        name, args = next(self.script)
        function = SimpleNamespace(name=name, arguments=json.dumps(args))
        call = SimpleNamespace(id="call", function=function)
        message = SimpleNamespace(
            content=None,
            tool_calls=[call],
            model_dump=lambda **_: {
                "role": "assistant",
                "tool_calls": [{"function": {"name": name, "arguments": args}}],
            },
        )
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=message)])
