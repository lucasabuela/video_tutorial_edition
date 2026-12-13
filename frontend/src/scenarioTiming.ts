type Group = "steps" | "cuts";
type Edge = "start" | "end";

interface Interval {
  group: Group;
  index: number;
  start: number;
  end: number;
}

function intervals(scenario: Record<string, unknown>): Interval[] | null {
  const result: Interval[] = [];
  for (const group of ["steps", "cuts"] as const) {
    const entries = scenario[group];
    if (!Array.isArray(entries)) return null;
    for (const [index, entry] of entries.entries()) {
      if (entry === null || typeof entry !== "object") return null;
      const { start, end } = entry;
      if (
        typeof start !== "number" ||
        typeof end !== "number" ||
        !Number.isFinite(start) ||
        !Number.isFinite(end) ||
        start < 0 ||
        end <= start
      )
        return null;
      result.push({ group, index, start, end });
    }
  }
  return result.sort((a, b) => a.start - b.start);
}

export interface BoundaryLimits {
  min: number;
  max: number;
  value: number;
}

/** A boundary belongs to two adjacent intervals. The recording endpoints stay fixed. */
function sharedBoundary(
  scenario: Record<string, unknown>,
  stepIndex: number,
  edge: Edge,
) {
  const sequence = intervals(scenario);
  if (!sequence) return null;
  const index = sequence.findIndex(
    (part) => part.group === "steps" && part.index === stepIndex,
  );
  if (index === -1) return null;
  const left = sequence[edge === "start" ? index - 1 : index];
  const right = sequence[edge === "start" ? index : index + 1];
  if (!left || !right || Math.abs(left.end - right.start) > 0.11) return null;
  return { left, right };
}

function minimumLength(part: Interval): number {
  return Math.min(part.group === "steps" ? 1 : 0.1, part.end - part.start);
}

export function stepBoundaryLimits(
  scenario: Record<string, unknown>,
  stepIndex: number,
  edge: Edge,
): BoundaryLimits | null {
  const boundary = sharedBoundary(scenario, stepIndex, edge);
  if (!boundary) return null;
  const { left, right } = boundary;
  const min = left.start + minimumLength(left);
  const max = right.end - minimumLength(right);
  if (max < min) return null;
  return { min, max, value: edge === "start" ? right.start : left.end };
}

export function moveStepBoundary(
  scenario: Record<string, unknown>,
  stepIndex: number,
  edge: Edge,
  seconds: number,
  duration: number,
): Record<string, unknown> | null {
  const boundary = sharedBoundary(scenario, stepIndex, edge);
  const limits = stepBoundaryLimits(scenario, stepIndex, edge);
  if (
    !boundary ||
    !limits ||
    !Number.isFinite(seconds) ||
    !Number.isFinite(duration) ||
    seconds < limits.min - 1e-9 ||
    seconds > limits.max + 1e-9 ||
    seconds > duration
  )
    return null;

  const { left, right } = boundary;
  const shifted = (group: Group) =>
    (scenario[group] as Record<string, unknown>[]).map((entry, index) => {
      if (left.group === group && left.index === index) return { ...entry, end: seconds };
      if (right.group === group && right.index === index)
        return { ...entry, start: seconds };
      return entry;
    });
  return { ...scenario, steps: shifted("steps"), cuts: shifted("cuts") };
}
