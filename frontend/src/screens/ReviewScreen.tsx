import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { Collapsible } from "@astryxdesign/core/Collapsible";
import { Heading } from "@astryxdesign/core/Heading";
import { NumberInput } from "@astryxdesign/core/NumberInput";
import { Text } from "@astryxdesign/core/Text";
import { TextArea } from "@astryxdesign/core/TextArea";
import { TextInput } from "@astryxdesign/core/TextInput";
import { useRef, useState } from "react";

import { SourceTimeline } from "../SourceTimeline";
import { moveStepBoundary, stepBoundaryLimits } from "../scenarioTiming";
import { isTooShort, MIN_SPOKEN_WORDS } from "../spokenWords";
import styles from "./Screens.module.css";

interface ReviewScreenProps {
  sourceUrl: string;
  scenarioText: string;
  onScenarioTextChange: (text: string) => void;
  canApprove: boolean;
  onApprove: (scenario: Record<string, unknown>) => void;
}

/** One step at a time: the timeline chooses which one is edited. */
export function ReviewScreen({
  sourceUrl,
  scenarioText,
  onScenarioTextChange,
  canApprove,
  onApprove,
}: ReviewScreenProps) {
  const [selectedStep, setSelectedStep] = useState(0);
  const [duration, setDuration] = useState(0);
  const [time, setTime] = useState(0);
  const [videoError, setVideoError] = useState(false);
  const video = useRef<HTMLVideoElement>(null);

  const scenario = parseScenario(scenarioText);
  const steps = scenario ? scenarioSteps(scenario) : [];
  const index = Math.min(selectedStep, Math.max(0, steps.length - 1));
  const step = steps[index];
  const shortStep = steps.findIndex(({ spoken }) => isTooShort(spoken));
  const cards = scenario ? BOOKENDS.filter(({ key }) => isRecord(scenario[key])) : [];
  const shortCard = cards.find(({ key }) =>
    isTooShort(scenario && isRecord(scenario[key]) ? scenario[key].spoken : ""),
  );

  function seek(seconds: number) {
    if (!video.current || video.current.readyState === 0) return;
    video.current.pause();
    video.current.currentTime = seconds;
    setTime(seconds);
  }

  function selectStep(next: number) {
    setSelectedStep(next);
    const seconds = steps[next]?.start;
    if (typeof seconds === "number") seek(seconds);
  }

  function limits(edge: "start" | "end") {
    return scenario ? stepBoundaryLimits(scenario, index, edge) : null;
  }

  function save(updated: Record<string, unknown>) {
    onScenarioTextChange(JSON.stringify(updated, null, 2));
  }

  function moveBoundary(edge: "start" | "end", value: number) {
    if (!scenario || !Number.isFinite(value) || duration <= 0) return;
    const seconds = Math.round(value * 10) / 10;
    const updated = moveStepBoundary(scenario, index, edge, seconds, duration);
    if (!updated) return;
    save(updated);
    seek(seconds);
  }

  function updateField(field: string, value: string) {
    if (!scenario) return;
    save({
      ...scenario,
      steps: steps.map((current, position) =>
        position === index ? { ...current, [field]: value } : current,
      ),
    });
  }

  function updateCard(key: string, field: string, value: string) {
    if (!scenario || !isRecord(scenario[key])) return;
    save({ ...scenario, [key]: { ...scenario[key], [field]: value } });
  }

  return (
    <>
      <div className={styles.review}>
        <div className={styles.group}>
          {/* biome-ignore lint/a11y/useMediaCaption: the recording has no caption track. */}
          <video
            className={styles.video}
            ref={video}
            controls
            preload="metadata"
            aria-label="Enregistrement source"
            src={sourceUrl}
            onError={() => setVideoError(true)}
            onLoadedMetadata={(event) => {
              const seconds = event.currentTarget.duration;
              setDuration(Number.isFinite(seconds) ? seconds : 0);
            }}
            onTimeUpdate={(event) => setTime(event.currentTarget.currentTime)}
          />
          {videoError && (
            <Banner
              status="error"
              title="L’enregistrement source n’est pas disponible pour ce projet."
            />
          )}
          <SourceTimeline
            steps={steps}
            selectedStep={index}
            duration={duration}
            time={time}
            onSelect={selectStep}
            boundaryLimits={limits}
            onMoveBoundary={moveBoundary}
          />
        </div>

        {step && (
          <fieldset className={styles.fields} key={index}>
            <legend>
              <Heading level={2}>
                Étape {index + 1} sur {steps.length}
              </Heading>
            </legend>
            <TextInput
              label="Titre"
              value={String(step.title ?? "")}
              onChange={(value) => updateField("title", value)}
            />
            <TextArea
              label="Description"
              rows={3}
              value={String(step.narration ?? "")}
              onChange={(value) => updateField("narration", value)}
            />
            <TextArea
              label="Voix off"
              rows={3}
              value={String(step.spoken ?? "")}
              status={
                isTooShort(step.spoken)
                  ? {
                      type: "error",
                      message: `Au moins ${MIN_SPOKEN_WORDS} mots : la voix prononce mal les phrases plus courtes.`,
                    }
                  : undefined
              }
              onChange={(value) => updateField("spoken", value)}
            />
            <Collapsible trigger="Bornes exactes" defaultIsOpen={false}>
              <div className={styles.bounds}>
                {(["start", "end"] as const).map((edge) => {
                  const range = limits(edge);
                  return (
                    <NumberInput
                      key={edge}
                      label={edge === "start" ? "Début" : "Fin"}
                      units="s"
                      step={0.1}
                      min={range?.min}
                      max={range?.max}
                      value={typeof step[edge] === "number" ? step[edge] : null}
                      isDisabled={!range || duration <= 0}
                      onChange={(value) => moveBoundary(edge, value)}
                    />
                  );
                })}
              </div>
            </Collapsible>
          </fieldset>
        )}
      </div>

      <div className={styles.actions}>
        <Button
          variant="primary"
          size="lg"
          isDisabled={!canApprove || !scenario || shortStep !== -1 || !!shortCard}
          onClick={() => scenario && onApprove(scenario)}
          label="Approuver et monter"
        />
        {shortStep !== -1 && (
          <Text color="secondary">
            Allongez la voix off de l’étape {shortStep + 1} pour continuer.
          </Text>
        )}
        {shortStep === -1 && shortCard && (
          <Text color="secondary">
            Allongez la voix off de {shortCard.of} pour continuer.
          </Text>
        )}
        {!scenario && (
          <Text color="secondary">Corrigez le JSON du scénario pour continuer.</Text>
        )}
      </div>

      {scenario && cards.length > 0 && (
        <fieldset className={styles.fields}>
          <legend>
            <Heading level={2}>Introduction et conclusion</Heading>
          </legend>
          <TextInput
            label="Titre de la vidéo"
            value={String(scenario.title ?? "")}
            onChange={(value) => save({ ...scenario, title: value })}
          />
          {cards.map(({ key, label }) => {
            const card = scenario[key] as Record<string, unknown>;
            return (
              <div key={key} className={styles.fields}>
                <TextArea
                  label={`${label} : texte`}
                  rows={2}
                  value={String(card.narration ?? "")}
                  onChange={(value) => updateCard(key, "narration", value)}
                />
                <TextArea
                  label={`${label} : voix off`}
                  rows={2}
                  value={String(card.spoken ?? "")}
                  status={
                    isTooShort(card.spoken)
                      ? {
                          type: "error",
                          message: `Au moins ${MIN_SPOKEN_WORDS} mots : la voix prononce mal les phrases plus courtes.`,
                        }
                      : undefined
                  }
                  onChange={(value) => updateCard(key, "spoken", value)}
                />
              </div>
            );
          })}
        </fieldset>
      )}

      <Collapsible trigger="Scénario complet (JSON)" defaultIsOpen={false}>
        <TextArea
          label="Scénario JSON"
          isLabelHidden
          rows={14}
          hasSpellCheck={false}
          value={scenarioText}
          status={
            scenario ? undefined : { type: "error", message: "Ce JSON n’est pas valide." }
          }
          onChange={onScenarioTextChange}
        />
      </Collapsible>
    </>
  );
}

/** The cards that open and close the video, drawn by the worker from the plan. */
const BOOKENDS = [
  { key: "intro", label: "Introduction", of: "l’introduction" },
  { key: "outro", label: "Conclusion", of: "la conclusion" },
] as const;

export function parseScenario(text: string): Record<string, unknown> | null {
  try {
    const value: unknown = JSON.parse(text);
    return isRecord(value) ? value : null;
  } catch {
    return null;
  }
}

function scenarioSteps(scenario: Record<string, unknown>): Record<string, unknown>[] {
  return Array.isArray(scenario.steps)
    ? scenario.steps.map((step: unknown) => (isRecord(step) ? step : {}))
    : [];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
