# 0013 — Test the pilot on any approved recording

- Date: 2026-12-15
- Status: proposed

## Context

The pilot of 0011 accepts a single recording, the blurred 7-Zip demonstration, through its SHA-256. Several of the pipeline's assumptions came from it: its size (1280x814), its silence, its subject in the prompts, and a worker that copied `data/runs/7zip/source.mp4` rather than the uploaded file. The team has received other example recordings, whose authors agreed that their frames are sent to OpenAI during tests, and wants to try the pilot on them. They arrive through the frontend, so their digests are not known in advance.

## Decision

- **Setting.** `TUTOGEN_PILOT_ACCEPT_ANY_RECORDING` (default `false`) makes the API, the worker and the video endpoint accept any uploaded recording. Off, only the 7-Zip digest is accepted, as before. Only `1/true/yes` and `0/false/no` are read; any other value stops the API and the worker, so a typo never opens the pilot.
- **Source.** The worker copies the uploaded file and checks that its SHA-256 is still the one saved at upload (`pilot_source_unavailable` otherwise).
- **Sound.** Narrated recordings are accepted and their sound is dropped: the pilot keeps the synthetic French voice. A recording accepted by the pilot may have no audio track.
- **Format.** The size given to the editing agent is measured on the base video; odd sizes are rounded down to even ones for libx264. Frames sent to the planner are at most 1280 px wide.
- **Overview.** The planner's first 50 frames are spread over the whole recording (every 3 s or more), instead of covering only its first 150 s.
- **Prompts** no longer assume 7-Zip, a silent recording or blurred areas.

## Supersedes

- **0011, Fixture.** "Only the known digest of the blurred fixture is accepted" now holds only while the setting is off. With the setting on, the person who sets it answers for the consent of every recording uploaded.

## Consequences

- Setting the flag sends frames and narration of any uploaded recording to OpenAI. It must stay off on any shared or deployed instance, until the pilot uses Aristote (0011).
- The original voice of a narrated recording is lost; keeping it is a separate piece of work.
- Still assumed: French narration, 30 fps output, at most 300 s per recording.
