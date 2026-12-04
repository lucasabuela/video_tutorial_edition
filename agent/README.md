# agent/

The agent proposes a scenario from a screen recording: a model reads the transcript, looks at the frames it chooses, and submits a draft that the runtime checks. Decisions and their reasons: [`docs/decisions/0005-minimal-agent.md`](../docs/decisions/0005-minimal-agent.md).

- `contract.py`: the types exchanged with the worker.
- `runtime.py`: `propose_scenario` and the loop.
- `prompts/system.md`: the rules given to the model.

## Calling the agent

The worker calls one function:

```python
from openai import OpenAI

from agent.contract import AgentError, AgentInputs, Segment
from agent.runtime import propose_scenario

inputs = AgentInputs(
    duration=224.7,
    segments=[Segment(start=0.0, end=13.4, text="Voici un tutoriel…"), ...],
    screen_changes=[26.0, 83.3, ...],
    context="Tutorial on Regressi",
    previous=None,  # for a revision: the latest saved version
    comment=None,   # for a revision: the user's comment
)
client = OpenAI(base_url="https://llm.aristote.education/v1", api_key=...)
try:
    result = propose_scenario(inputs, frames, schema, validate, client)
except AgentError as error:
    ...  # store error.messages, report the error
```

## What the worker provides

- `inputs`: the preprocessing results, converted to `AgentInputs`. Segments are numbered by their position in the list; the model cites them by that number.
- `frames`: any object with a method `get_frame(time: float) -> bytes` returning the frame at `time` seconds as JPEG. It must succeed for any time between 0 and `duration`: past the last frame, which the audio can outlast, it returns the last frame. Its tests belong with the worker, on a video generated with ffmpeg whose audio outlasts its video.
- `schema`: the scenario's JSON schema. It becomes the parameters of the `submit_scenario` tool. Until the backend defines it, a draft is in [`tests/fixtures/draft_scenario_schema.json`](../tests/fixtures/draft_scenario_schema.json).
- `validate`: a function returning the list of errors found in a scenario (empty if valid). It must guarantee the structure that the evidence check relies on: `steps`, each with numeric `start` and `end` and `evidence.segments` and `evidence.frames`.
- `client`: an OpenAI-compatible client. Optional: `model` (default `qwen-3.8-27b`) and `limits` (`Limits(max_model_calls=30, request_timeout=600.0)`).

## What the worker gets back and stores

- On success, an `AgentResult`: `scenario`, which the worker checks again and saves as a new version, and `messages`, the full history of model and tool calls.
- On failure (limit reached, model or network error, failure of `get_frame`), an `AgentError` whose `messages` holds the history up to the failure.

The agent saves nothing and writes no log: storing the scenario and the history is the worker's job.

## Testing

- `uv run pytest` runs `tests/agent/` with a fake model client and fake frames, without a GPU or the network.
- `uv run python scripts/try_agent.py [recording dir] [context]` runs the agent with the real model on a POC recording, standing in for the worker. It needs `ARISTOTE_API_KEY` in `.env`, and writes `scenario.json` and `history.json` to `data/runs/<recording name>/<date and time>/`.
