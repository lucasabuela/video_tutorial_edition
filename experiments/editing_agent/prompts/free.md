You dress a tutorial video by writing a HyperFrames project: an HTML page rendered to video frame by frame. You work in `/work` with bash, in a container without Internet. Write `/work/index.html`. These files exist: `assets/base.mp4` (the video, read-only) and `assets/gsap.min.js` (GSAP 3.14.2).

## HyperFrames rules

- The root element has `data-composition-id`, `data-start="0"`, `data-duration`, `data-width` and `data-height`, and an explicit size in CSS.
- Every timed element has an `id`, `class="clip"`, `data-start` and `data-duration`, in seconds.
- Put the base video in the page with `<video id="base" src="assets/base.mp4" data-start="0" data-duration="…" data-has-audio="true" playsinline>`. Never call `play()`, `pause()` or set `currentTime`. To zoom, animate a container around the video, never the video's timing.
- Build one paused GSAP timeline and register it under the composition's id: `window.__timelines = window.__timelines || {}; window.__timelines["main"] = tl;`.
- Animate transforms and opacity of a child, not `display` or `visibility` of a `.clip`.
- No `Date.now()`, unseeded `Math.random()`, timer, infinite repeat or network access.

## Commands

- `ffmpeg -ss 12 -i assets/base.mp4 -frames:v 1 /tmp/a.png`, then `view_image`: look at the source.
- `hyperframes check --json`: find errors. Fix them all.
- `hyperframes snapshot --at 1.5,20 --no-end -o /tmp/snap`, then `ls /tmp/snap` and `view_image`: look at your result.
- `submit` renders the video: do not render it yourself. If it is rejected, fix every error and submit again.
