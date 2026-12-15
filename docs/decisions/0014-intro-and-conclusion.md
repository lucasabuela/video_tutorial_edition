# 0014 — Intro and conclusion cards, slower pacing

- Date: 2026-12-15
- Status: proposed

## Context

The pilot's videos start on the first click and end on the last one: nothing tells the viewer the goal, nor sums up what was done. The team also found them rushed: 0.7 s of silence between two sentences, actions sped up to ×1.5, and zooms of about 0.36 s chosen by Terra, on almost every step. Three designs were compared on a 7-Zip mockup; the team chose the mascot (design C), with the CentraleSupélec logo on both cards.

## Decision

- **Content.** The plan gains two optional objects, `intro` and `outro`, each with `narration` and `spoken`, at least 5 words and at most 160 characters spoken. Terra writes them with the plan, and the user reviews them with it. The intro card shows the plan's title and the intro's narration. The conclusion card shows « Bravo, c’est fait ! » and **the step titles, listed by code**, so that its text cannot claim anything the steps do not show. Plans without them stay valid and get no card.
- **Voice.** `voice.py` says and checks `intro.wav` and `outro.wav` like the steps. A sentence that is still misheard stops the job with `voice_intro_rejected` or `voice_outro_rejected`.
- **Drawing.** `bookends.py` writes one HyperFrames project per card from a fixed template: mascot, speech bubble, logo, a paused GSAP timeline with 0.5 s movements. The model never writes them. The card lasts 0.9 s, then the voice, then 1.2 s, and at least 4 s.
- **Rendering.** The cards are saved in `bookends/`, which each trial copies, so revisions and re-renders reuse them unchanged. Once the body is accepted, `trial.py` renders them with the body's Docker image and render command. The pinned ffmpeg of that image then joins intro, body and conclusion, each part's sound trimmed to its picture, without date or encoder version in the file. `trial.py`'s checks of the body are unchanged.
- **Pacing.** In `voice.py`, 0.6 s of silence before each step's voice and 1.0 s after it (were 0.3 and 0.4 s), and speed-ups of ×1.15 at most (were ×1.5); beyond, the picture is held, as before.
- **One voice call.** `say` takes every sentence of the job at once, so Pocket TTS and PyTorch load once instead of once per sentence. Only a misheard sentence is said again, alone. Each text is seeded on its own, so its sound does not depend on the others. Pocket TTS stays on the CPU: Docker on macOS cannot reach the Apple GPU, and the model is small and generates one piece after another.
- **Zooms.** The brief asks for 0.8 to 1 s to zoom in and out, `sine.inOut`, a scale of 1.6 at most, at least 1.5 s at full image between two zooms, or a direct move to a nearby area. The planner asks for a zoom only when the area cannot be read at full screen. These are instructions to the model, not checks.

## Consequences

- Videos get longer: about 1 s per step, plus 10 to 15 s of cards.
- Measured on the 7-Zip demonstration: rendering the cards and joining them took about 40 s. Two renders of the same cards gave identical sound and identical intro and body frames. The conclusion's frames differed slightly (PSNR 52.6 dB on average, 48 dB at worst, invisible). Rendering is reproducible to the eye, not to the byte.
- Measured on the 7 steps, intro and conclusion of the 7-Zip demonstration, on an M1 in Docker: the voice took 62 s in one call instead of 120 s one by one, and the 9 sounds were identical to the byte.
- If Terra still zooms too fast, the next step is for code to write the zooms, as the `templates` variant of `trial.py` does, with Terra only naming the area.
- The logo and the mascot are copied into each saved project, so a re-render does not depend on the repository's current assets.
