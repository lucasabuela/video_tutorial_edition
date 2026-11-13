# Scenario format

The scenario is the explicit intermediate format between analysis and editing (fiche, S2). It is produced by `tutogen.generation`, reviewed by the user, then consumed by `tutogen.editing`. Its schema is implemented in `tutogen.scenario`.

## Content required by the fiche

Title, numbered steps, text of each step, timestamps; each step is anchored to an interval of the recording.

## Schema

To be written (S2).

## Invariants

- No invented step: each step corresponds to a real interval of the recording.

## Format versioning

To be written.
