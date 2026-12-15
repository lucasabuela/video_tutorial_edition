# 0008 — Minimal agent

- Date: 2026-12-01
- Status: partly superseded by 0011

## Context

[0004](0004-agent-and-model.md) describes the target agent. This decision defines its first version, with as few features as possible. Preprocessing, preview and final rendering are worker code. Points of 0004 not covered here remain targets for later versions.

## Decision

- **Scope:** the agent only produces a draft scenario. `agent/runtime.py` exposes one function, called by the worker: `propose_scenario(inputs, frames, schema, validate, client, model, limits)`. The worker checks and saves the result; the agent never saves anything.
- **Contract:** `agent/contract.py` defines the input types and the frame source's interface; the worker converts its own data to them. The worker passes in the scenario's JSON schema and a `validate` function returning the errors found in a scenario. `validate` enforces every rule that holds for any scenario, whoever wrote it (listed in `agent/README.md`): the backend needs the same rules for manual edits, and a single implementation cannot drift into rejecting, after the job, a draft the agent accepted. The runtime checks only the evidence, which is specific to the agent.
- **Revision:** for a comment, the agent also receives the latest saved version and the new comment, without earlier comments.
- **Input:** the first message contains only text: the context prompt, the timestamped transcript (numbered segments) and the times of screen changes, all produced by the worker's preprocessing. The agent requests the images it needs.
- **Runtime:** a thin loop written in `agent/`, calling an OpenAI-compatible chat API with the `openai` SDK. No agent framework; LangGraph is reconsidered only if several agents are needed.
- **Tools:** two.
  - `get_frame(time)` returns the image directly in the tool message. Checked on 2026-12-01 with `scripts/check_tool_image.py` for Qwen 3.8 and Gemma 4.
  - `submit_scenario(scenario)`: its parameters are the scenario's schema. The runtime checks the draft with `validate`, then checks the evidence. If it is valid, the job ends; otherwise, the errors go back to the model.
  - `agent/` defines the tools' interface; the worker implements `get_frame`. There is no terminal, file access, skill, MCP tool, excerpt test or workspace.
  - `get_frame` succeeds for any time between 0 and the recording's duration, which includes the audio: past the last frame, it returns the last frame. On the POC video, the last frame starts at 224.5 s, the audio ends at 224.68 s, and ffmpeg returns nothing in between. Any failure of `get_frame` fails the job.
- **Evidence:** each step cites at least one piece of evidence, as `{"segments": [12, 13], "frames": [42.0]}`: transcript segment numbers and frame times. The runtime rejects evidence outside the step's interval and frames the model had not received before the reply containing the submission: a frame requested in that same reply was not seen. In a revision, frames cited by the previous version count as received, since that version was checked when it was saved.
- **Untrusted content:** the transcript, text on screen and the context prompt are placed in delimited blocks, with the rule that instructions inside them are never followed. Actual protection relies on the restricted tools and the checks of the draft.
- **Prompt:** the editing rules that apply to the scenario, taken from `POC/CLAUDE.md` (cutting rule, original voice and order kept, meaning never changed, short on-screen text), are in one system prompt, `agent/prompts/system.md`, written in English. The scenario's user-facing text is in the language of the recording.
- **Limits:** a maximum number of model calls per job, a timeout per request and a maximum number of frames per job, enforced by the runtime. Reaching the first two fails the job with an explicit error. The frame limit bounds the context, since every frame is sent again with each later model call: past it, `get_frame` returns an error and the model can still submit; the first message states it. Every frame sent counts, including a time requested twice; frames cited by a previous version do not, since they are not sent. The initial values (30 calls, 600 s, 60 frames) are placeholders, to be set after the first measurements; the first real runs used 18 frames.
- **Recording:** the agent returns the full message history with the scenario; on failure, the error carries it. The worker stores it. The agent writes no log.
- **Model:** `qwen-3.8-27b` through Aristote (CentraleSupélec, OpenAI-compatible, `https://llm.aristote.education/v1`), with default settings. Fallback: `gemma-4-31b`. The key is `ARISTOTE_API_KEY` in the `.env` file.
- **Scenario format:** defined by the backend. First draft to agree on: a title; steps with start, end, title, text and evidence; speed-ups on intervals without speech. What lies outside every step is cut; each step title is both an on-screen title and a chapter.
- **Tests:** `tests/agent/` uses a fake model client and fake tools, so `uv run pytest` needs neither a GPU nor the network. Runs with the real model are evaluations. Until the worker exists, `scripts/try_agent.py` stands in for it to run the agent on a POC recording, and writes each run to `data/runs/`.

## Consequences

- Compared with 0004, this version drops: audio activity and provisional segments from preprocessing; the workspace and its notes; excerpt tests; skills; reading rendered videos to handle feedback (a revision sees only the latest version and the comment).
- Speech cuts are implicit in the draft format, whereas [0002](0002-scenario-and-rendering.md) requires the user to accept each one. The format must make them explicit before review is implemented.
- The comparison with a fixed pipeline required by 0004 needs a small corpus of raw recordings annotated with step boundaries. It is not part of the agent's code.
- The agent depends on Aristote's availability and quotas, which are managed by CentraleSupélec's IT department and not documented.
- Transcripts and frames are sent to Aristote, which is infrastructure controlled by the school, as 0004 requires.
