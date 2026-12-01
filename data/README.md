# data/

Videos are not versioned: only this file, the manifest and the annotations of the evaluation set are (see `.gitignore`).

- `eval/`: frozen evaluation set.
  - `manifest.*`: one line per recording (file, hash, source, annotator, rights).
  - `annotations/`: human annotations (step boundaries, reference scenarios).
  - the videos themselves: stored outside git, location to be decided (see `docs/decisions/`).
