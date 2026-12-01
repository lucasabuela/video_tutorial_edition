# 0004 — Agent and model

- Date: 2026-12-01
- Status: proposed

## Context

The agent must be able to adapt its analysis without controlling approval or final rendering. Text on screen, speech and prompts may contain malicious instructions.

## Decision

- **Input:** one narrated MP4 and an optional context prompt. Initial limits: 10 minutes (to be adjusted after measurements), French, one speaker. Silent recordings and click logs are out of scope. The prompt gives context; it is not evidence that a step happened.
- **Preprocessing:** code prepares the transcript, audio activity, screen changes and provisional segments. The agent gets an overview and can request details from any part of the recording.
- **Agent:** a single agent chooses which analyses to run and in what order. The LLM requests tool calls; the runtime checks that they are allowed before running them. The agent can observe, build the draft and test short excerpts. It cannot start preview or final rendering, use a terminal or run arbitrary ffmpeg commands. More agents may be added later if needed.
- **Files:** each agent job has its own workspace. The agent can write notes there, but changes the draft scenario only through dedicated tools. Inputs, preprocessing results and skills are read-only. It may read saved scenarios and rendered videos to handle feedback, but cannot change them. It cannot access other projects, secrets or the rest of the server. Code enforces these permissions, including against path and link escapes.
- **Model:** the target is a replaceable open-weight model on infrastructure controlled by the school.

## Consequences

- Cost and results will vary more than with a fixed pipeline, and the model must use tools reliably. The agent will be compared with a simple fixed pipeline using the same model and preprocessing. If it brings no measurable benefit, the fixed pipeline will be used.
- Restricted tools limit the possible damage from prompt injection but do not prevent the agent from being misled.
- Human feedback alone is not enough for this comparison or to meet the brief's evaluation requirements. The POC video had already been edited. It can reveal technical problems, but cannot be used to judge time savings or editing quality on raw recordings.
