import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { Icon } from "@astryxdesign/core/Icon";
import { Step, Stepper } from "@astryxdesign/core/Stepper";
import { Text } from "@astryxdesign/core/Text";
import { VisuallyHidden } from "@astryxdesign/core/VisuallyHidden";
import { useEffect, useState } from "react";

import type { Run } from "../api/projects";
import { eventLabel, failureLabel, rejectedStep } from "../runLabels";
import {
  formatDuration,
  isActive,
  journeySteps,
  type ProgressStep,
  stageElapsed,
} from "../runProgress";
import styles from "./Screens.module.css";

/** The same request cannot succeed: the scenario or the recording must change. */
const NOT_RETRYABLE = new Set(["invalid_scenario", "unsupported_pilot_recording"]);

interface ProgressScreenProps {
  run: Run;
  planRun: Run | undefined;
  busy: boolean;
  onRetry: () => void;
  onReview: () => void;
  onShowResult: () => void;
  onNewProject: () => void;
}

export function ProgressScreen({ run, planRun, ...actions }: ProgressScreenProps) {
  const steps = journeySteps(run, planRun);
  const active = steps.findIndex(
    ({ state }) => state === "current" || state === "failed",
  );
  return (
    <>
      {run.status === "failed" ? (
        <Failure run={run} {...actions} />
      ) : (
        <Text as="p" color="secondary">
          Vous pouvez fermer cet onglet et revenir plus tard avec ce navigateur.
        </Text>
      )}
      {/* Announces each new step, but not the time that passes. */}
      <VisuallyHidden role="status">
        {isActive(run) && active >= 0 && `${steps[active].label} : en cours`}
      </VisuallyHidden>
      <Stepper
        activeStep={active === -1 ? steps.length : active}
        orientation="vertical"
        indicatorPosition="on-track"
        label="Progression"
        className={styles.stepper}
      >
        {steps.map((step, index) => (
          <Step
            key={step.id}
            step={index}
            label={step.label}
            description={stepDescription(step)}
            endContent={<StepTime step={step} />}
            status={step.state === "failed" ? "error" : undefined}
            indicator={
              step.state === "failed" ? (
                <Icon icon="error" size="sm" color="error" />
              ) : undefined
            }
          />
        ))}
      </Stepper>
    </>
  );
}

/** Says what happened, and offers the one action that can fix it. */
function Failure({
  run,
  busy,
  onRetry,
  onReview,
  onShowResult,
  onNewProject,
}: Omit<ProgressScreenProps, "planRun">) {
  const retry = {
    label: run.kind === "plan" ? "Relancer l’analyse" : "Relancer le montage",
    onClick: onRetry,
  };
  const action =
    run.error === "unsupported_pilot_recording"
      ? { label: "Choisir une autre vidéo", onClick: onNewProject }
      : run.kind === "revise"
        ? // The API does not return the instruction: it has to be sent again.
          { label: "Reformuler la retouche", onClick: onShowResult }
        : NOT_RETRYABLE.has(run.error ?? "") || rejectedStep(run.error)
          ? { label: "Corriger le scénario", onClick: onReview }
          : retry;
  return (
    <div className={styles.group}>
      <Banner
        status="error"
        title={
          { plan: "L’analyse", edit: "Le montage", revise: "La retouche" }[run.kind] +
          " a échoué"
        }
        description={failureLabel(run.error)}
      />
      <div>
        <Button variant="primary" size="lg" isDisabled={busy} {...action} />
      </div>
    </div>
  );
}

function stepDescription({ id, state, run, stage }: ProgressStep): string | undefined {
  if (id === "review" && state === "upcoming")
    return "Rien n’est monté sans votre accord";
  if (state !== "current" || !run) return undefined;
  if (run.status === "queued") return "En attente de démarrage";
  const last = run.events.filter((event) => event.stage === stage).at(-1);
  // "Started" says nothing more than the current step itself.
  return last && !last.message.startsWith("stage:")
    ? eventLabel(last.message)
    : undefined;
}

function StepTime({ step: { run, stage, state } }: { step: ProgressStep }) {
  const [now, setNow] = useState(Date.now);
  const running = state === "current";
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running]);

  if (!run || !stage || state === "upcoming") return null;
  const elapsed = stageElapsed(run, stage, now);
  if (elapsed === null) return null;
  return (
    <time className={styles.stepTime}>
      <Text type="supporting" hasTabularNumbers>
        {formatDuration(Math.max(0, elapsed) / 1000)}
      </Text>
    </time>
  );
}
