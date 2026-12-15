"""Blur the personal areas of the 7-Zip recording and drop its sound, locally.

Run before any frame leaves the computer. Times are in seconds; areas are
(x, y, width, height) in the 1280x814 output, found by looking at the frames.

Usage: uv run python experiments/editing_agent/redact.py SOURCE OUTPUT
"""

import subprocess
import sys

AREAS = [
    (0, 60, (1216, 0, 40, 36)),  # browser profile picture
    (0, 11.2, (1200, 70, 80, 74)),  # Google profile picture
    (0, 1.3, (220, 408, 840, 406)),  # search history, shortcuts, recent tabs
    (5.3, 6.3, (220, 480, 840, 334)),  # shortcuts and recent tabs, again
    (0, 6.3, (0, 44, 860, 34)),  # bookmarks
    (43.9, 45.4, (320, 370, 660, 380)),  # Start menu: recent documents, full name
    (43.9, 44.5, (270, 360, 760, 454)),  # the same, while the menu slides in
    (49.3, 50.0, (150, 96, 280, 48)),  # 7-Zip: the same path, while it opens
    (49.3, 54.6, (174, 100, 240, 26)),  # 7-Zip: path in the window's title
    (49.3, 54.6, (174, 192, 240, 26)),  # 7-Zip: path in the address bar
    (49.3, 54.6, (150, 240, 116, 160)),  # 7-Zip: file names
]


def main() -> None:
    source, output = sys.argv[1:]
    graph = "[0:v]scale=1280:814,setsar=1[v0]"
    for i, (start, end, (x, y, w, h)) in enumerate(AREAS):
        graph += (
            f";[v{i}]split[a{i}][b{i}]"
            f";[b{i}]crop={w}:{h}:{x}:{y},avgblur=25,avgblur=25[c{i}]"
            f";[a{i}][c{i}]overlay={x}:{y}:enable='between(t,{start},{end})'[v{i + 1}]"
        )
    subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-y", "-i", source, "-filter_complex", graph),
            *("-map", f"[v{len(AREAS)}]", "-an", "-map_metadata", "-1"),
            *("-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", "-g", "30"),
            *("-movflags", "+faststart", output),
        ],
        check=True,
    )


if __name__ == "__main__":
    main()
