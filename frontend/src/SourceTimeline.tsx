import { type CSSProperties, type PointerEvent, useRef } from "react";

import type { BoundaryLimits } from "./scenarioTiming";

type Edge = "start" | "end";
type Step = Record<string, unknown>;

interface TimelineProps {
  steps: Step[];
  selectedStep: number;
  duration: number;
  time: number | null;
  onSelect: (index: number) => void;
  boundaryLimits: (edge: Edge) => BoundaryLimits | null;
  onMoveBoundary: (edge: Edge, seconds: number) => void;
}

export function SourceTimeline({
  steps,
  selectedStep,
  duration,
  time,
  onSelect,
  boundaryLimits,
  onMoveBoundary,
}: TimelineProps) {
  const track = useRef<HTMLDivElement>(null);

  const percent = (seconds: number) =>
    `${Math.min(100, Math.max(0, (seconds / duration) * 100))}%`;

  function movePointer(event: PointerEvent<HTMLButtonElement>, edge: Edge) {
    const bounds = track.current?.getBoundingClientRect();
    if (!bounds?.width || !event.currentTarget.hasPointerCapture(event.pointerId)) return;
    onMoveBoundary(edge, ((event.clientX - bounds.left) / bounds.width) * duration);
  }

  if (duration <= 0 || steps.length === 0) return null;

  return (
    <section className="source-timeline" aria-label="Chronologie du scénario">
      <div className="timeline-label">
        <span>Chronologie source</span>
        <span className="tabular">
          {timecode(time ?? 0)} / {timecode(duration)}
        </span>
      </div>
      <div className="timeline-track" ref={track}>
        {steps.map((segment, index) => {
          const start = segment.start;
          const end = segment.end;
          if (typeof start !== "number" || typeof end !== "number" || end <= start)
            return null;
          const title = String(segment.title ?? `Étape ${index + 1}`);
          return (
            <button
              // biome-ignore lint/suspicious/noArrayIndexKey: scenario edits preserve step order.
              key={index}
              className="timeline-segment"
              type="button"
              aria-pressed={selectedStep === index}
              aria-label={`${title}, ${timecode(start)} à ${timecode(end)}`}
              title={title}
              style={
                { "--start": percent(start), "--end": percent(end) } as CSSProperties
              }
              onClick={() => onSelect(index)}
            >
              <span>{index + 1}</span>
              <span>{title}</span>
            </button>
          );
        })}
        {time !== null && (
          <span
            className="timeline-playhead"
            aria-hidden="true"
            style={{ left: percent(time) }}
          />
        )}
        {(["start", "end"] as const).map((edge) => {
          const limits = boundaryLimits(edge);
          if (!limits) return null;
          const seconds = limits.value;
          const label = edge === "start" ? "Début de l’étape" : "Fin de l’étape";
          return (
            <button
              type="button"
              role="slider"
              className="timeline-handle"
              key={edge}
              aria-label={label}
              aria-valuemin={limits.min}
              aria-valuemax={limits.max}
              aria-valuenow={seconds}
              aria-valuetext={timecode(seconds)}
              title={label}
              style={{ left: percent(seconds) }}
              onPointerDown={(event) =>
                event.currentTarget.setPointerCapture(event.pointerId)
              }
              onPointerMove={(event) => movePointer(event, edge)}
              onKeyDown={(event) => {
                const direction =
                  event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
                if (!direction) return;
                event.preventDefault();
                onMoveBoundary(edge, seconds + direction * (event.shiftKey ? 1 : 0.1));
              }}
            />
          );
        })}
      </div>
      <div className="timeline-ruler" aria-hidden="true">
        {[0, 0.25, 0.5, 0.75, 1].map((mark) => (
          <span key={mark}>{timecode(mark * duration)}</span>
        ))}
      </div>
    </section>
  );
}

export function timecode(seconds: number): string {
  const tenths = Math.round(seconds * 10);
  const minutes = Math.floor(tenths / 600);
  const remainder = Math.floor((tenths % 600) / 10);
  return `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")},${tenths % 10}`;
}
