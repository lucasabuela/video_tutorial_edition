# Review axes

Paste one brief, whole, into each `code-reviewer` prompt. The split into separate axes comes
from Matt Pocock's `code-review` skill (Standards and Spec); the Skeptic and Minimalist briefs
come from the reviewer lenses of Lauren Tan's `adversarial-review` skill. Both are adapted here.

## Correctness

Assume the code is wrong and find where. Ask:

- Which inputs, states or orderings break it? Empty, huge, duplicated, cancelled, retried.
- Which error paths are unhandled, swallowed, or leave state half-written?
- What runs concurrently (requests, worker tasks, the job queue) and what do they share?
- Does every invariant of `CLAUDE.md` still hold? In particular: the order of `COMMIT` and
  video file operations, no database connection held while receiving a video, one
  `AsyncSession` per operation, upload limits checked by the API with no `await` between the
  check and the reservation, no step without a real interval of the recording.
- What does the author believe is true that no test proves?
- Do the new tests fail when the code is broken, and do they run at all (`testpaths`, CI)?

## Standards

Does the diff follow this repository's written rules? Report:

- (a) every breach of a documented rule, citing the file and the rule: `CLAUDE.md`
  (dependency rules, invariants, conventions), `docs/decisions/*`, `tests/test_architecture.py`;
- (b) any smell of `smells.md` you see, named and with the hunk quoted.

A documented rule can be a hard breach. Smells are always judgement calls, and a documented
rule of the repository overrides them. Skip what Ruff, mypy, Biome or `tsc` already enforce.

## Spec

Does the diff do what was asked? Quote the spec line for each finding. Report:

- (a) requirements that are missing or only partly done;
- (b) behaviour in the diff that nobody asked for (scope creep);
- (c) requirements that look done but whose implementation looks wrong;
- (d) a design decision taken in the code without its file in `docs/decisions/`.

If there is no spec beyond the PR title, say "no spec available" and stop.

## Security

Load the `security-audit` skill and follow its diff review guidance in guidance mode: read and
report, without audit files or sub-agents. Focus on what this diff changes: uploads and file
paths, input validation, secrets and settings, SQL, subprocess calls to ffmpeg, calls to model
APIs (prompt injection from recordings or transcripts), and new dependencies.

## Minimalist

Assume the diff is bigger than it needs to be. Ask:

- What can be deleted without losing what the PR body says it does?
- Which abstraction, parameter, option or setting has a single use?
- Which problem does it solve that the project does not have yet?
- Is this the simplest path to the outcome, or the one that felt most thorough?

Each finding names what to delete or inline, and why nothing is lost.
