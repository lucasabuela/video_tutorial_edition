import type { Run } from "./api/projects";

export type StepState = "done" | "current" | "failed" | "upcoming";

export interface ProgressStep {
  id: string;
  label: string;
  state: StepState;
  /** The run and worker stage behind this step, if any: they hold its activity. */
  run?: Run;
  stage?: string;
}

const EDITING_STEPS = [
  { id: "voice", label: "Voix off" },
  { id: "cuts", label: "Assemblage de la vidéo" },
  { id: "overlays", label: "Titres et zooms" },
  { id: "rendering", label: "Rendu et contrôles" },
];

export function isActive(run: Run): boolean {
  return run.status === "queued" || run.status === "running";
}

/** Stage changes only: tool calls and verified sentences do not change the stage. */
function stageMarkers(run: Run) {
  return run.events.filter((event) => event.message.startsWith("stage:"));
}

/** The worker stage of a run, including the one where it failed. */
export function currentStage(run: Run): string | null {
  return stageMarkers(run).at(-1)?.stage ?? null;
}

/**
 * Milliseconds spent in a stage, which the worker can enter several times. Null if
 * the end is unknown: the API gives no end date for the last stage of a run.
 */
export function stageElapsed(run: Run, stage: string, now: number): number | null {
  const markers = stageMarkers(run);
  let milliseconds = 0;
  for (const [index, marker] of markers.entries()) {
    if (marker.stage !== stage) continue;
    const next = markers[index + 1];
    const end = next ? Date.parse(next.at ?? "") : isActive(run) ? now : Number.NaN;
    milliseconds += Math.max(0, end - Date.parse(marker.at ?? ""));
  }
  return milliseconds > 0 ? milliseconds : null;
}

/**
 * The whole journey, from the analysis to the video. The user's review is one of
 * its steps: nothing is edited before the approval. A revision only redoes the last
 * two steps.
 */
export function journeySteps(run: Run, planRun: Run | undefined): ProgressStep[] {
  const editing = EDITING_STEPS.map((step) => ({ ...step, run, stage: step.id }));
  const before =
    run.kind === "revise"
      ? []
      : [
          {
            id: "planning",
            label: "Analyse et scénario",
            run: run.kind === "plan" ? run : planRun,
            stage: "planning",
          },
          run.kind === "plan"
            ? { id: "review", label: "Votre relecture" }
            : // An edit starts by checking the approved scenario.
              { id: "review", label: "Scénario validé", run, stage: "planning" },
        ];
  const steps = [...before, ...(run.kind === "revise" ? editing.slice(2) : editing)];

  const stage = currentStage(run);
  const found = steps.findIndex((step) => step.run === run && step.stage === stage);
  const first = steps.findIndex((step) => step.run === run);
  const current = found === -1 ? first : found;
  return steps.map((step, index) => ({
    ...step,
    state:
      index < current
        ? "done"
        : index > current
          ? "upcoming"
          : run.status === "failed"
            ? "failed"
            : run.status === "succeeded"
              ? "done"
              : "current",
  }));
}

/** Writes 192 as "3 min 12 s". */
export function formatDuration(seconds: number): string {
  const total = Math.round(seconds);
  const minutes = Math.floor(total / 60);
  return minutes > 0 ? `${minutes} min ${total % 60} s` : `${total} s`;
}
