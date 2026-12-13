import type { Run, RunEvent } from "./api/projects";
import { currentStage, isActive } from "./runProgress";

export type ToolCall = NonNullable<RunEvent["tool"]>;

/** The tool calls of one model reply: the model can ask for several at once. */
export interface ToolTurn {
  id: string;
  calls: ToolCall[];
}

export interface StageActivity {
  stage: string;
  state: "done" | "current" | "failed";
  turns: ToolTurn[];
}

/**
 * Groups the events of a run by stage, then by model reply. The worker names each
 * call "<stage>:<reply>-<call>", for example "voice:2-3".
 */
export function runActivity(run: Run): StageActivity[] {
  const stages = new Map<string, Map<string, ToolCall[]>>();
  for (const { stage, message, tool } of run.events) {
    if (!tool && !message.startsWith("stage:")) continue;
    const turns = stages.get(stage) ?? new Map<string, ToolCall[]>();
    stages.set(stage, turns);
    if (!tool) continue;
    const turn = tool.id.replace(/-\d+$/, "");
    turns.set(turn, [...(turns.get(turn) ?? []), tool]);
  }
  const last = currentStage(run);
  return [...stages].map(([stage, turns]) => ({
    stage,
    state:
      stage !== last || run.status === "succeeded"
        ? "done"
        : isActive(run)
          ? "current"
          : "failed",
    turns: [...turns].map(([id, calls]) => ({ id, calls })),
  }));
}

export interface KindActivity {
  kind: Run["kind"];
  /** Oldest first: every launch after the first one is a new attempt. */
  attempts: Run[];
}

/** Groups the runs by what was asked for, in the order of the journey. */
export function activityByKind(runs: Run[]): KindActivity[] {
  const oldestFirst = [...runs].reverse();
  return (["plan", "edit", "revise"] as const)
    .map((kind) => ({ kind, attempts: oldestFirst.filter((run) => run.kind === kind) }))
    .filter(({ attempts }) => attempts.length > 0);
}
