# Editing agent trial

Can a model dress an approved cut with [HyperFrames](https://github.com/heygen-com/hyperframes), and how much freedom should it have? Throwaway code, independent of the application: nothing here is decided yet.

Code cuts the recording (`base.mp4`, 46.7 s of the POC video). The model must then add three titles and one zoom, in one of two ways:

| Variant | The model… | Tools |
| --- | --- | --- |
| `free` | writes the HyperFrames project itself | `bash`, `view_image`, `submit` |
| `templates` | chooses texts, times, positions and the zoomed area; `templates.py` writes the HTML | `view_video`, `preview`, `submit` |

Both get the same brief (`prompts/brief.md`), limits and final checks: no error from `hyperframes check`, a successful render, the duration of `base.mp4`, and its voice, in sync. Errors go back to the model.

## Running it

Docker must be running, and ffmpeg installed.

1. Build the image, once: `docker build -t tutogen-editing-trial experiments/editing_agent`
   For narration, also build `docker build -t tutogen-editing-voice experiments/editing_agent/voice`.
   The voice is made offline; each sound is then transcribed by OpenAI to check it, so `voice.py` needs `OPENAI_API_KEY` whatever its `--model`.
2. Check the chain without any API call: `uv run python experiments/editing_agent/trial.py templates --dry-run` (also with `free`).
3. Add `OPENAI_API_KEY=…` to `.env`, at the repository root (not versioned). `OPENAI_BASE_URL` selects another OpenAI-compatible provider, called through Chat Completions; OpenAI itself is called through its Responses API, which its recent models require for tools.
4. Run each variant with the same model, which must accept images and tool calls:
   - `uv run python experiments/editing_agent/trial.py free --model <name>`
   - `uv run python experiments/editing_agent/trial.py templates --model <name>`

**These runs send the transcript and frames of the recording to the provider.** The POC video is public; do not use a sensitive recording with an outside provider.

## Results

Each run writes to `data/runs/editing/<date>-<variant>-<model>/`: `final.mp4`, `project.html`, `check.json`, `history.json` and `result.json` (outcome, duration, model calls, errors, rejected submissions, images, tokens, estimated cost). `final.mp4` is also kept when the voice check fails: read `outcome` first.

Code cannot judge the editing. Watch each `final.mp4` and answer:

- Are the three titles correct, readable, at the right time, and never over something useful?
- Does the zoom show the dialog while the axes are being chosen, and end before the third step?
- Was anything added that was not asked for?

One run proves little, as results vary: do at least three per variant.

## Isolation

The model's commands run in a container without network, capabilities or secrets, with limited memory, processors and time. `base.mp4` is its only host file, read-only. The API key stays in the host process, which makes the model calls. A container is not a virtual machine: this is enough for a trial, not yet for recordings from unknown users.


## Worker CLI and saved revisions

The plan format and its rules are the backend's (`backend/plan/format.py`,
decision 0015): the scripts import them through `backend_path.py`. `plan.py` also
writes `still.json`, which the worker keeps on the plan job and gives back to
`voice.py --still` for the edit; without `--still`, `voice.py` measures the still
passages again with ffmpeg.

Planning and voice retain the Aristote/Qwen default. Pass `--model gpt-6.1-terra`
to either stage to use the shared OpenAI Responses adapter:

```sh
uv run python experiments/editing_agent/plan.py SOURCE OUTPUT --model gpt-6.1-terra
uv run python experiments/editing_agent/plan.py SOURCE --validate-only PLAN.json
uv run python experiments/editing_agent/voice.py SOURCE PLAN.json OUTPUT --mascot --still PLAN_OUTPUT/still.json --model gpt-6.1-terra
uv run python experiments/editing_agent/trial.py free --project VOICE_OUTPUT --model gpt-6.1-terra --output NEW_OUTPUT
uv run python experiments/editing_agent/trial.py free --revise-from PRIOR_OUTPUT --revision-request "Requested changes" --model gpt-6.1-terra --output NEW_OUTPUT
uv run python experiments/editing_agent/trial.py free --rerender-from PRIOR_OUTPUT --output NEW_OUTPUT
```

`--revision-request-file PATH` is an alternative to inline revision text. Trial
outputs must be new directories. Prior outputs remain untouched. Each trial saves
`base.mp4`, `brief.md`, and the complete HTML project and local assets in `project/`;
installed `node_modules`, skills and Git metadata are excluded. Rerendering needs
no model or API key. Both revision and rerender check that the final video retains
the verified base audio. Docker always uses `--network none`.

When the plan has `intro` and `outro`, `voice.py` also writes `bookends/`: the
intro and conclusion cards, drawn by `bookends.py` from a fixed template (mascot,
bubble, CentraleSupélec logo), with their verified voices. Each trial copies it and,
once the body is accepted, renders the cards with the same image and joins them to
it; `final.mp4` is then card, body and card. See
`docs/decisions/0014-intro-and-conclusion.md`.

Progress lines begin with `TUTOGEN_EVENT ` followed by a JSON object with `stage`
and `message`. Model/tool milestones contain no command arguments or credentials.
Plan and voice save cumulative token usage and estimated cost after each call in
`plan-result.json` and `voice-result.json`, and copy the successful summary to
`result.json`. The estimate excludes the transcriptions, under one cent per video.
Unknown model prices produce `null`, never zero. Trial exits
nonzero when no edit is accepted. `TUTOGEN_SANDBOX_LABEL` adds a Docker label
`tutogen.job=<value>` for worker cleanup after process termination.
