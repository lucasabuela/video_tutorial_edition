# 0015 — The backend owns the plan format

- Date: 2026-12-16
- Status: proposed

## Context

Decision 0011 says that the backend defines the plan format and checks each version before saving it. In fact the format and its rules lived in `experiments/editing_agent/plan.py`, as JSON schema dicts and `validate_plan`. `JobService.enqueue` only checked that the plan was not empty, saved it, and the worker checked it later with `plan.py --validate-only`, then again in `voice.py`. A plan the user corrected badly was accepted, then failed a few seconds later as `invalid_scenario`, with no word about which field was wrong. The frontend repeats some rules (5 words, 0.11 s) and misses others.

Two rules need facts about the recording: its duration, saved at upload, and its still passages, which an ffmpeg `freezedetect` pass over the whole video finds in several seconds, too slow for an HTTP request.

## Decision

- **One implementation.** `backend/plan/format.py` defines the plan with Pydantic (`Plan`, `Step`, `Cut`, `Speech`) and every rule: the constants `TOLERANCE` (0.11 s), `MIN_SPOKEN_WORDS` (5), `MAX_BOOKEND_CHARACTERS` (160), `CHARACTERS_PER_SECOND` (18) and `SPARE_SECONDS` (3) move there unchanged. `plan.py` and `voice.py` import it; only the ffmpeg detection of still passages (`STILL_SECONDS`) stays in `plan.py`.
- **Where each rule lives.** The model checks the shape and the rules that need only the plan: texts not empty, 5 words, 160 characters, end after start, speech that fits its step, at least one step, steps in order. `recording_errors(plan, RecordingFacts(duration, still))` checks the rules about the recording: bounds, coverage with a 0.11 s tolerance, and still waiting. We chose an explicit argument over a Pydantic validation context: a context is an untyped dict, and a caller who forgets it would skip those rules silently; an argument is required and checked by mypy. `validate_plan` runs both and raises `InvalidPlan` with every error found, the shape first.
- **Bounded, linear validation.** `JobService.enqueue` validates on the API's event loop, inside the transaction that locks the project row, so one request must not be able to make it slow. A word is a whitespace-separated chunk with at least one letter or digit (`\w`), as before, but `spoken_words` now counts chunks in one pass: the former regex `\S*\w\S*` backtracked quadratically on a long chunk without a word character (16 000 `!` took 2.4 s; the 200 kB request cap allowed minutes). The plan also has length limits, checked by Pydantic before any rule reads the text:

  | Field | Limit | Largest in the 11 plans made so far |
  |---|---|---|
  | `title`, step `title` | 200 characters (`MAX_LABEL_CHARACTERS`) | 43 (the prompt asks for at most eight words) |
  | step `zoom`, cut `reason` | 500 (`MAX_NOTE_CHARACTERS`) | 63 |
  | `narration`, `spoken` (steps, intro, outro) | 2 000 (`MAX_SPEECH_CHARACTERS`), about 110 s of voice | 177 |
  | `steps`, `cuts` | 100 each (`MAX_PARTS`), one every 3 s of a 300 s recording | 8 and 9 |

  The bookends' `spoken` keeps its 160 characters (decision 0014). The limits are an order of magnitude above real plans, so that no user correction meets them; they bound the work per request, not the style, which the prompt and the other rules handle. A 422 returns at most the first 50 errors (`MAX_REPORTED_ERRORS`) and `error_count`, the number of errors found. With these bounds, validating a plan twice the size of the request cap takes about 10 ms, so it stays on the event loop: running it in `asyncio.to_thread` would not shorten the time the row lock and the connection are held, and would add a thread hop to every edit.
- **Strictness.** Numbers must be finite JSON numbers, never `true` or `"3"`, and texts must be strings, as before. Unknown fields are dropped rather than refused, so that stored plans and model answers with an extra field stay valid; the saved plan is the model's output, without them. `intro` and `outro` stay optional (decision 0014).
- **Checked when queued.** `JobService.enqueue` validates an edit's plan before saving it, against `recordings.duration_seconds` and the still passages of its parent plan job. An invalid plan gets `422` with `{"code": "invalid_scenario", "errors": [{"location": ["steps", 0, "spoken"], "type": "too_few_words", "message": "…"}], "error_count": 1}`: `location` is the path in the plan's JSON, indexes from 0; `type` is stable for the frontend; `message` is English text built by code, never an exception's text.
- **Still passages are stored.** `plan.py` writes `still.json` next to `plan.json`; the worker saves it on the plan job, in the new nullable column `jobs.still_passages` (`[[start, end], …]`). The API then validates without ffmpeg, against the facts the model's plan was checked with. They belong to the plan job rather than to the recording because they depend on the detection threshold in force when the plan was made. Plan jobs made before this decision have none: the waiting rule is then skipped at enqueue, and `voice.py` still applies it. An unreadable stored value is treated the same way, and logged without its content: the worker checked it before saving it, so it is a server fault that the user cannot fix, and refusing would block every edit of that plan.
- **The worker no longer runs `plan.py --validate-only`** before an edit: it ran a second `freezedetect` pass to repeat the check of the API. `voice.py` still validates its plan when it starts, for direct runs and older plans; it then emits `Invalid plan`, which the worker reports as `invalid_scenario`, not `voice_failed`. The worker gives it the plan job's still passages, read from `jobs.still_passages` when the job is claimed, in a `still.json` of the edit's work directory passed as `--still`: the rules are checked against the facts the API used, without a second `freezedetect` pass. Without `--still` (a direct run, or a plan job whose passages are unknown), `voice.py` measures them with ffmpeg as before. `--validate-only` stays for manual use.
- **The model's tool.** The `submit` schema is generated from `Plan` (`tool_parameters`), reduced to the keywords the tool always used: `type`, `properties`, `required`, `items`. A test compares it with the dict sent before; it is identical, so the providers that accepted it still do. Every property stays required there, `intro` and `outro` included: the model always writes them, while older plans without them stay valid. Bounds and text rules are not sent: code returns its errors to the model, as before.
- **Importing the backend from the scripts.** The worker runs `python experiments/editing_agent/plan.py`, so Python searches the script's folder, and the project is not installed (`package = false`). Each script imports `backend_path`, which appends the repository root to `sys.path`. Rejected: setting `PYTHONPATH` in the worker only, which breaks the documented manual runs; installing the project as a package, a larger change to the tooling and images. No moved code runs inside the sandbox or voice containers.
- `backend/plan` imports neither the database, the services, the API, the worker, `sqlalchemy` nor FastAPI (`tests/test_architecture.py`). `pydantic` becomes a direct dependency.

## Supersedes

- **0011 Local Terra pilot, "Planning".** "`plan.py` defines the plan format and `validate_plan`" becomes: `backend/plan/format.py` defines them and `plan.py` uses them. The backend now checks the plan before saving it, when the edit is queued, instead of in the worker.

## Consequences

- An invalid correction is refused at once with its errors, and the job never starts.
- One migration adds `jobs.still_passages`.
- The frontend should show the `errors` of a 422 on its fields, and drop or derive its copies of the rules (see the pull request).
- `still.json`, `voice.py --still` and the `Invalid plan` event are new contracts between the scripts and the worker; `tests/backend/worker/test_pilot.py` and `experiments/editing_agent/test_pipeline.py` check them.
