# 0011 — Local Terra editing pilot

- Date: 2026-12-13
- Status: proposed, partly superseded by 0013

## Context

Decisions 0001 to 0008 describe an agent that only drafts a scenario, which code then renders with ffmpeg. To try the whole workflow end to end, the team extended the agent's scope: it also writes the HyperFrames composition, rewrites the narration for the synthetic voice and applies revisions. The pilot runs on the approved, blurred 7-Zip fixture only. It replaces several points of 0001, 0002, 0003, 0006 and 0008, listed under "Supersedes".

## Decision

- **Jobs.** The React app polls the FastAPI run endpoint. The API records jobs in PostgreSQL. A separate worker claims jobs, renews their leases and records stages and tool names. There are three kinds of jobs: `plan`, `edit` and `revise`. A single job is active per project (unique index on active jobs). No job is held while a user reviews a plan.
- **Planning.** A plan job runs `experiments/editing_agent/plan.py`. The model sees up to 50 overview frames and the still passages, without a transcript, uses `view_frames` and `submit`, and reviews its first valid plan on frames of each step. Limits: 15 calls and 100 frames. `plan.py` defines the plan format and `validate_plan`: steps with `start`, `end`, `title`, `narration`, `spoken` and `zoom`, and cuts with a `reason`. Each step is still anchored to an interval of the recording, and the backend checks the plan before saving it.
- **Editing.** The user approves the plan before any preview. An edit job then runs the voice, the agent and the rendering in one job: Pocket TTS says the narration locally, `gpt-4o-transcribe` checks each sound, and the model is called only to respell a rejected sentence, twice at most (see "Checking the voice"). Terra then writes the HyperFrames project, choosing titles, zooms, layout and overlays, with `bash` in a sandbox container that the worker starts through the Docker socket, without network and with every capability dropped. Code still checks the tools and validates the result. Limits: 40 calls, 40 images, 1800 s and $2; the worker waits 55 minutes for this stage, so that the agent stops itself first.
- **Revisions.** A revise job reads the previous successful project's artifacts and the user's instruction, keeps its base and audio, and writes a new artifact directory. It creates no scenario version. Editing an approved plan starts a new edit.
- **Storage.** The scenario is stored on the job row (`jobs.scenario`), without a version number. Each attempt writes to `artifact_dir/<job>/<attempt>/`; the project, its renders and the final video are under `render/`. The rendered project, not the scenario, determines the video, so it is what each attempt keeps.
- **Rendering.** HyperFrames renders the saved project. Rendering an existing project does not call the model. A preview is published after the render and voice checks pass. User-facing events contain progress codes rather than model text, shell commands or raw errors.
- **Model.** Terra (`gpt-6.1-terra`) through the OpenAI API, for testing only. The target is the school's Aristote platform with GLM 5.3; the scripts still default to Qwen through Aristote. Frames, narration text and the synthetic voice go to OpenAI during tests; the voice is generated locally.
- **Fixture.** Only the known digest of the blurred fixture is accepted. The worker sends frames derived from that fixture and sandbox assets.

## Supersedes

- **0001 Components and jobs.** Agent, preview and final rendering are no longer separate jobs: an edit job runs voice, agent and rendering. The read-only period becomes "while a plan, edit or revise job is active". The agent runs as scripts launched by the worker, which define their own format; its commands run in the sandbox container. Compose also runs `migrate`, `editing-trial` and `editing-voice`, and the worker has the Docker socket. The consequence "agent permissions are enforced by code, not by a separate container" now reads: code and a container.
- **0002 Scenario and rendering.** The user approves a plan, and the agent chooses the edit afterwards; the scenario is an input, not every editing choice. The plan is approved without a preview, the only preview is the edit job's result, and only "the latest version" is not enforced. A revision changes the rendered project and creates no version. HyperFrames replaces ffmpeg, and reproducibility comes from the saved project. Pocket TTS replaces the original voice. Steps no longer cite evidence in the pilot; `agent/` still requires it. Kept: each step is anchored to an interval of the recording and the system never invents a step; the backend defines the format and checks each version before saving it; nothing is published automatically.
- **0003 Data and access.** Scenarios are stored on job rows without versions (see Storage). Rendered videos are stored under `artifact_dir/<job>/<attempt>/render/`. Kept, and extended to the artifacts: the 14-day retention and the access rules now also cover copies of the recording, voice files, projects and renders (see `docs/open_questions.md`).
- **0006 Database.** "Jobs and scenario versions" becomes jobs, with the scenario on the job row.
- **0008 Minimal agent.** The agent writes the composition, the narration and revisions, through `experiments/editing_agent/*.py` rather than `agent/runtime.py`. The input, tools, limits, model and scenario format are those above. Frames go to OpenAI during tests, not to Aristote.

## Consequences

- 0001, 0002, 0003, 0006 and 0008 are partly superseded; their other points still hold.
- The rendering invariants of `CLAUDE.md` follow the pilot: rendering depends on the recording and a saved project.
- Sending frames to OpenAI is acceptable only with the blurred fixture. Moving to Aristote with GLM 5.3 is required before real recordings are used.
- Retention must cover every artifact before production.

## Checking the voice

The text of each sentence is known, so listening only checks that the voice said
it. Code drives this: say, transcribe, compare. The model is called only to spell
a rejected sentence again, twice at most; then the run stops and names the
sentence to rewrite. Before, the model drove the loop and submitted the same
rejected sounds until the 15-minute limit.

`gpt-4o-transcribe` replaces the local Whisper, measured on 2026-12-13:

| Listener | Time per sentence | Badly said « Cliquez sur « Close » » |
|---|---|---|
| Whisper large-v3-turbo, 4 CPU (M1) | 20 to 80 s | nonsense |
| Kyutai stt-1b-en_fr, CPU | about 100 s | not tested |
| `gpt-4o-transcribe` | about 0.5 s | nonsense |
| `gpt-transcribe` | about 0.6 s | guesses the right sentence |
| `whisper-1` | about 1.1 s | sometimes guesses it |

Over 4 tries each, 8 good sounds scored 0.82 or more and 6 bad or incomplete
ones 0.50 or less, for a threshold of 0.75. One wrong word in a long sentence
still passes (0.86): misheard names make a stricter threshold unusable.

- Sentences of 3 words or fewer were garbled, whatever their spelling; those of 6
  words or more were not. `spoken` therefore needs at least 5 words.
- The synthetic voice is sent to OpenAI, which already receives its text.
- Without `OPENAI_API_KEY`, `openai/whisper-large-v3` through Hugging Face's
  Inference Providers (`HF_TOKEN`, prepaid credit) is used instead, added on
  2026-12-15 for a developer without an OpenAI key. It transcribed French speech
  correctly in about 2 s, but has not been measured on our synthetic voice: the
  0.75 threshold was set for `gpt-4o-transcribe`. Aristote serves no speech model
  to our key.
- Likewise, without `OPENAI_API_KEY`, the pilot uses `qwen-3.8-27b` through
  Aristote (`ARISTOTE_API_KEY`) instead of Terra, added on 2026-12-15. The worker
  then waits 130 minutes for the editing step instead of 55, as `trial.py` allows
  slower models more time. GLM 5.3 on Aristote cannot replace it: it refuses
  images.
- **OpenAI will shut down `gpt-4o-transcribe` on 2027-02-26.** Its replacement,
  `gpt-transcribe`, must not be adopted without repeating this comparison.

See [the architecture diagram](../architecture.excalidraw) and
[local startup instructions](../../backend/README.md#local-7-zip-pilot).
