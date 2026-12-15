# 0002 — Scenario and rendering

- Date: 2026-12-01
- Status: partly superseded by 0011

## Context

If the agent can still make choices after approval, the user has not approved the actual edit. A preview also makes pacing easier to judge than a scenario alone.

After faithfulness to the recording, priorities are, in order: low review effort, clarity, then video length.

## Decision

- The scenario holds the steps and all editing choices. It is the only reference for editing; agent notes do not control rendering.
- Each step is anchored to an interval of the recording and cites its evidence. The system never invents a step.
- The backend defines the format and checks each version before saving it. Saved versions are never modified.
- Code renders a preview of each version. In the frontend, the user reviews the scenario and preview together, without seeing the JSON. Contradictions between image and voice are reported there.
- The user can edit fields directly, without the agent, or send it a comment. Both create a new version. The frontend shows what changed. Edits based on an outdated version are rejected.
- Only the latest version can be approved, once its preview is ready. Approval applies to a specific scenario version and recording, identified by its hash. Final rendering starts only after approval. Later changes go through review again.
- Preview and final rendering use ffmpeg, without the agent. They use the same recording, scenario version and editing choices; only encoding quality differs. Reproducibility also requires fixed code, settings, assets and ffmpeg environment.
- The original voice and the order of explanations are kept, and speech is never sped up. Speech is kept by default; the user must accept each proposed speech cut individually. There is no synthetic voice.
- The user can watch and download the final video. Nothing is published automatically.

## Consequences

- Each new version requires another preview rendering.
- Code can check that an interval is valid, but not that its text matches the recording. Human review is still needed.
