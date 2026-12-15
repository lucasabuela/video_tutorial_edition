import { Collapsible } from "@astryxdesign/core/Collapsible";
import { StatusDot } from "@astryxdesign/core/StatusDot";
import { Text } from "@astryxdesign/core/Text";
import { TreeList, type TreeListItemData } from "@astryxdesign/core/TreeList";
import type { ReactNode } from "react";

import {
  activityByKind,
  type KindActivity,
  runActivity,
  type StageActivity,
  type ToolCall,
  type ToolTurn,
} from "../activityTree";
import type { Run } from "../api/projects";
import {
  eventLabel,
  failureLabel,
  kindLabel,
  stageLabel,
  statusLabel,
} from "../runLabels";
import { formatDuration, isActive, stageElapsed } from "../runProgress";
import styles from "./Activity.module.css";

type State = "done" | "current" | "failed";

const DOT_VARIANTS = { done: "success", current: "accent", failed: "error" } as const;

/**
 * What the agent did: analysis or editing, attempt, stage, then tool calls. Closed
 * until asked for, then only the latest attempt is open.
 */
export function Activity({ runs }: { runs: Run[] }) {
  return (
    <Collapsible trigger="Activité de l’agent" defaultIsOpen={false}>
      <div className={styles.tree}>
        <TreeList
          aria-label="Activité de l’agent"
          density="compact"
          items={activityByKind(runs).map((activity) => kindItem(activity, runs[0]))}
        />
      </div>
    </Collapsible>
  );
}

/** Shows the result of the last attempt; a single attempt needs no level of its own. */
function kindItem({ kind, attempts }: KindActivity, latest: Run): TreeListItemData {
  const last = attempts[attempts.length - 1];
  const isSingle = attempts.length === 1;
  return {
    id: kind,
    startContent: <Dot state={runState(last)} />,
    label: (
      <>
        <Text weight="medium">
          {kindLabel(kind)} · {statusLabel(last.status)}
        </Text>{" "}
        {!isSingle && <Text color="secondary">{attempts.length} tentatives</Text>}
      </>
    ),
    description: isSingle ? failure(last) : undefined,
    endContent: isSingle && <Result>{runDetails(last)}</Result>,
    isExpanded: last === latest,
    children: isSingle
      ? stageItems(last)
      : attempts.map((run, index) => attemptItem(run, index + 1, run === latest)),
  };
}

function attemptItem(run: Run, number: number, isLatest: boolean): TreeListItemData {
  return {
    id: run.id,
    startContent: <Dot state={runState(run)} />,
    label: `Tentative ${number} · ${statusLabel(run.status)}`,
    description: failure(run),
    endContent: <Result>{runDetails(run)}</Result>,
    isExpanded: isLatest,
    children: stageItems(run),
  };
}

function stageItems(run: Run): TreeListItemData[] | undefined {
  const stages = runActivity(run);
  return stages.length ? stages.map((stage) => stageItem(run, stage)) : undefined;
}

function runState(run: Run): State {
  return run.status === "failed" ? "failed" : isActive(run) ? "current" : "done";
}

function failure(run: Run): string | undefined {
  return run.status === "failed" ? failureLabel(run.error) : undefined;
}

function runDetails(run: Run): string {
  const cost = run.estimated_dollars?.toLocaleString("fr-FR", {
    style: "currency",
    currency: "USD",
  });
  return [startTime(run), cost && `Coût estimé : ${cost}`].filter(Boolean).join(" · ");
}

/** The API gives no start date: the first event is recorded as the run starts. */
function startTime({ events }: Run): string | null {
  const at = events[0]?.at;
  return at
    ? new Date(at).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })
    : null;
}

function stageItem(run: Run, { stage, state, turns }: StageActivity): TreeListItemData {
  // The current stage has a running clock in the stepper above.
  const elapsed = state === "done" ? stageElapsed(run, stage, 0) : null;
  const word = { done: "", current: "En cours", failed: "Échec" }[state];
  return {
    id: `${run.id}/${stage}`,
    startContent: <Dot state={state} />,
    label: stageLabel(stage),
    endContent: <Result>{word || (elapsed && formatDuration(elapsed / 1000))}</Result>,
    isExpanded: true,
    children: turns.length ? turns.map((turn) => turnItem(run, turn)) : undefined,
  };
}

/** One call needs no group: it is shown directly under its stage. */
function turnItem(run: Run, { id, calls }: ToolTurn): TreeListItemData {
  if (calls.length === 1) return callItem(run, calls[0]);
  const states = calls.map((call) => callState(run, call));
  const state = states.includes("failed")
    ? "failed"
    : states.includes("current")
      ? "current"
      : "done";
  const names = [...new Set(calls.map((call) => call.name))];
  const total = calls.reduce((sum, call) => sum + (call.elapsed_ms ?? 0), 0);
  return {
    id: `${run.id}/${id}`,
    startContent: <Dot state={state} />,
    label: (
      <>
        <code className={styles.tool}>{names.join(", ")}</code>{" "}
        <Text color="secondary">{calls.length} appels</Text>
      </>
    ),
    endContent: <Result>{duration(total)}</Result>,
    // A problem, or the call in progress, must not be hidden in a closed group.
    isExpanded: state !== "done",
    children: calls.map((call) => callItem(run, call)),
  };
}

function callItem(run: Run, call: ToolCall): TreeListItemData {
  return {
    id: `${run.id}/${call.id}`,
    startContent: <Dot state={callState(run, call)} />,
    label: (
      <>
        <code className={styles.tool}>{call.name}</code>{" "}
        <Text color="secondary">{eventLabel(`tool:${call.name}`)}</Text>
      </>
    ),
    endContent: <Result>{callResult(call, isActive(run))}</Result>,
  };
}

/** A call still "running" in a finished run was interrupted. */
function callState(run: Run, { status }: ToolCall): State {
  if (status === "succeeded") return "done";
  return status === "running" && isActive(run) ? "current" : "failed";
}

/** The duration says that a call succeeded: only the other results need a word. */
function callResult({ status, elapsed_ms }: ToolCall, active: boolean): string {
  if (status === "running") return active ? "En cours" : "Interrompu";
  const problem = { succeeded: "", failed: "Erreur", rejected: "Refusé" }[status];
  return [problem, elapsed_ms === null ? "" : duration(elapsed_ms)]
    .filter(Boolean)
    .join(" · ");
}

function duration(milliseconds: number): string {
  return milliseconds < 1000 ? `${milliseconds} ms` : formatDuration(milliseconds / 1000);
}

function Result({ children }: { children: ReactNode }) {
  return (
    <Text type="supporting" hasTabularNumbers>
      {children}
    </Text>
  );
}

function Dot({ state }: { state: State }) {
  return (
    <StatusDot
      variant={DOT_VARIANTS[state]}
      label={{ done: "Terminé", current: "En cours", failed: "Échec" }[state]}
      isPulsing={state === "current"}
    />
  );
}
