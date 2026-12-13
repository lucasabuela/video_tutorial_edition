import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Heading } from "@astryxdesign/core/Heading";
import { useCallback, useEffect, useRef, useState } from "react";

import { listRuns, type Run, startRun } from "./api/projects";
import { Activity } from "./components/Activity";
import { isActive } from "./runProgress";
import { ProgressScreen } from "./screens/ProgressScreen";
import { ResultScreen } from "./screens/ResultScreen";
import { parseScenario, ReviewScreen } from "./screens/ReviewScreen";
import "./ProjectWorkspace.css";

const STORAGE_KEY = "tutogen.projectId";

type View = "progress" | "review" | "result";

interface ProjectWorkspaceProps {
  projectId: string;
  /** Set when the user has just asked for the analysis, never when reopening. */
  startAnalysis: boolean;
  onNewProject: () => void;
}

/** Loads the runs of a project, and shows the one screen that matters now. */
export function ProjectWorkspace({
  projectId,
  startAnalysis,
  onNewProject,
}: ProjectWorkspaceProps) {
  const [runs, setRuns] = useState<Run[]>([]);
  const [scenarioText, setScenarioText] = useState("");
  const [instruction, setInstruction] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  // The screen chosen by the user, until the latest run or its status changes.
  const [chosen, setChosen] = useState<{ key: string; view: View } | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const planStarted = useRef(false);
  const editorPlanId = useRef<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const current = await listRuns(projectId);
      setRuns(current);
      const plan = current.find(isReadyPlan);
      // Only once per plan: never over the changes of the user.
      if (plan && editorPlanId.current !== plan.id) {
        editorPlanId.current = plan.id;
        const edited = current.find(
          (run) => run.kind === "edit" && run.parent_id === plan.id && run.scenario,
        );
        setScenarioText(JSON.stringify(edited?.scenario ?? plan.scenario, null, 2));
      }
      setLoaded(true);
      setRefreshError(null);
    } catch (reason) {
      setRefreshError(
        reason instanceof Error ? reason.message : "Impossible de charger le projet.",
      );
    }
  }, [projectId]);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, projectId);
    let timer: number | undefined;
    let cancelled = false;
    const poll = async () => {
      await refresh();
      if (!cancelled) timer = window.setTimeout(poll, 1800);
    };
    void poll();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [projectId, refresh]);

  const latest = runs.at(0);
  const planRun = runs.find(isReadyPlan);
  const completed = runs.find((run) => run.status === "succeeded" && run.video_url);
  const completedId = completed?.id;
  const running = runs.some(isActive);
  const title = parseScenario(scenarioText)?.title;
  const sourceUrl = `/api/projects/${encodeURIComponent(projectId)}/source`;

  const viewKey = latest ? `${latest.id}-${latest.status}` : "";
  const defaultView: View =
    latest?.status !== "succeeded"
      ? "progress"
      : latest.kind === "plan"
        ? "review"
        : "result";
  const view = chosen?.key === viewKey ? chosen.view : defaultView;

  // The instruction was applied: the next one starts empty.
  useEffect(() => {
    if (completedId) setInstruction("");
  }, [completedId]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: one-time bootstrap is guarded by a ref.
  useEffect(() => {
    if (startAnalysis && loaded && runs.length === 0 && !error && !planStarted.current) {
      planStarted.current = true;
      void launch({ kind: "plan" });
    }
    // Only after the user's request, and never if the project already has a run.
  }, [startAnalysis, runs.length, error, loaded]);

  async function launch(input: Parameters<typeof startRun>[1]) {
    setBusy(true);
    setError(null);
    try {
      const run = await startRun(projectId, input);
      setRuns((current) => [run, ...current.filter((item) => item.id !== run.id)]);
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Impossible de démarrer cette étape.",
      );
    } finally {
      setBusy(false);
    }
  }

  function retry() {
    if (latest?.kind === "plan") void launch({ kind: "plan" });
    else if (latest?.kind === "edit" && latest.parent_id && latest.scenario)
      void launch({
        kind: "edit",
        parent_id: latest.parent_id,
        scenario: latest.scenario,
      });
  }

  function show(next: View) {
    setChosen({ key: viewKey, view: next });
    // The button that was used disappears: keep the keyboard position in the project.
    heading.current?.focus();
  }

  /** The way back to the main screen, or to what already exists while waiting. */
  const otherView =
    view !== defaultView
      ? {
          label: {
            progress: "Voir la progression",
            review: "Revenir au scénario",
            result: "Revenir à la vidéo",
          }[defaultView],
          onClick: () => show(defaultView),
        }
      : view === "progress" && completed
        ? { label: "Voir la dernière vidéo", onClick: () => show("result") }
        : view === "progress" && planRun
          ? { label: "Voir le scénario", onClick: () => show("review") }
          : null;

  return (
    <section className="project-workspace" aria-label="Tutoriel">
      <div className="workspace-nav">
        <Button variant="ghost" onClick={onNewProject} label="Nouveau tutoriel" />
        {otherView && <Button variant="ghost" {...otherView} />}
      </div>
      <Heading level={1} ref={heading} tabIndex={-1}>
        {typeof title === "string" && title.trim()
          ? title
          : loaded
            ? "Analyse de la vidéo"
            : "Chargement du tutoriel"}
      </Heading>

      {(error || refreshError) && <Banner status="error" title={error ?? refreshError} />}

      {loaded && !latest && (!startAnalysis || error) && (
        <EmptyState
          title="L’analyse n’a pas encore commencé"
          headingLevel={2}
          actions={
            <Button
              variant="primary"
              size="lg"
              isDisabled={busy}
              onClick={() => void launch({ kind: "plan" })}
              label="Lancer l’analyse"
            />
          }
        />
      )}
      {latest && view === "progress" && (
        <ProgressScreen
          run={latest}
          planRun={planRun}
          busy={busy}
          onRetry={retry}
          onReview={() => show("review")}
          onShowResult={() => show("result")}
          onNewProject={onNewProject}
        />
      )}
      {planRun && view === "review" && (
        <ReviewScreen
          sourceUrl={sourceUrl}
          scenarioText={scenarioText}
          onScenarioTextChange={setScenarioText}
          canApprove={!busy && !running}
          onApprove={(scenario) =>
            void launch({ kind: "edit", parent_id: planRun.id, scenario })
          }
        />
      )}
      {completed?.video_url && view === "result" && (
        <ResultScreen
          key={completed.id}
          videoUrl={completed.video_url}
          sourceUrl={sourceUrl}
          instruction={instruction}
          onInstructionChange={setInstruction}
          canRevise={!busy && !running}
          onRevise={() =>
            void launch({
              kind: "revise",
              parent_id: completed.id,
              instruction: instruction.trim(),
            })
          }
          onReview={() => show("review")}
        />
      )}
      {latest && <Activity runs={runs} />}
    </section>
  );
}

function isReadyPlan(run: Run): boolean {
  return run.kind === "plan" && run.status === "succeeded" && run.scenario !== null;
}

export function getSavedProjectId(): string | null {
  return localStorage.getItem(STORAGE_KEY);
}
