import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";

import { expect, type Page, test } from "@playwright/test";

/** The project's API is simulated: no worker runs, and no model is ever called. */
const PROJECT = "11111111-1111-4111-8111-111111111111";
const PLAN = "22222222-2222-4222-8222-222222222222";
const EDIT = "33333333-3333-4333-8333-333333333333";

const SCENARIO = {
  title: "Installer 7-Zip",
  steps: [
    { start: 0, end: 8, title: "Chercher", ...said("Cherchez le site de 7-Zip.") },
    { start: 8, end: 20, title: "Installer", ...said("Cliquez sur le bouton Install.") },
  ],
  cuts: [],
};

type Run = Record<string, unknown>;
type Posted = Record<string, unknown>;

test("creates a tutorial, and starts the analysis only once", async ({
  page,
}, testInfo) => {
  const api = await mockProject(page, testInfo.outputPath("source.mp4"), []);
  await page.route("**/api/recordings", (route) =>
    route.fulfill({
      status: 201,
      json: { id: "recording", project_id: PROJECT, duration_seconds: 20 },
    }),
  );
  await page.goto("/");

  const send = page.getByRole("button", { name: "Lancer l’analyse" });
  await expect(send).toBeDisabled();

  const video = { name: "demo.mp4", mimeType: "video/mp4", buffer: Buffer.from("video") };
  const input = page.locator('input[type="file"]');
  await input.setInputFiles(video);
  await page.getByRole("button", { name: "Effacer Enregistrement d’écran" }).click();
  await expect(page.getByText("demo.mp4", { exact: true })).toHaveCount(0);

  await input.setInputFiles(video);
  await expect(page.getByText("demo.mp4", { exact: true })).toBeVisible();
  expect(api.posted).toEqual([]);
  await send.click();

  await expect(currentStep(page)).toContainText("Analyse et scénario");

  await page.reload();
  await expect(currentStep(page)).toContainText("Analyse et scénario");
  await page.getByRole("button", { name: "Nouveau tutoriel" }).click();
  await page.getByRole("button", { name: "Reprendre le dernier tutoriel" }).click();
  await expect(currentStep(page)).toContainText("Analyse et scénario");
  expect(api.posted).toEqual([{ kind: "plan" }]);
});

test("never starts an analysis by itself when a project is reopened", async ({
  page,
}, testInfo) => {
  const api = await mockProject(page, testInfo.outputPath("source.mp4"), []);
  await openProject(page);

  const start = page.getByRole("button", { name: "Lancer l’analyse" });
  await expect(start).toBeVisible();
  expect(api.posted).toEqual([]);
  await start.click();
  await expect(currentStep(page)).toContainText("Analyse et scénario");
  expect(api.posted).toEqual([{ kind: "plan" }]);
});

test("shows the stage, its time and its tool calls", async ({ page }, testInfo) => {
  await mockProject(page, testInfo.outputPath("source.mp4"), [voiceRun(), planRun()]);
  await openProject(page);

  await expect(currentStep(page)).toContainText("Voix off");
  await expect(currentStep(page)).toContainText("Phrase 1/2 vérifiée");
  await expect(currentStep(page).locator("time")).toHaveText(/^1 min 3\d s$/);

  // Hidden until asked for, then shown as run > stage > tool calls.
  const tree = page.getByRole("tree", { name: "Activité de l’agent" });
  await expect(tree).toBeHidden();
  await page.getByRole("button", { name: "Activité de l’agent" }).click();
  const node = (name: RegExp, level: number) =>
    tree.locator(`[role="treeitem"][aria-level="${level}"]`).filter({ hasText: name });
  await expect(node(/Montage · En cours/, 1)).toHaveAttribute("aria-expanded", "true");
  await expect(node(/Génération de la voix/, 2)).toBeVisible();
  await expect(node(/^bash/, 3)).toBeVisible();

  // Calls made together are one closed group; a lone call has no group.
  const group = node(/listen 2 appels/, 3);
  await expect(group).toHaveAttribute("aria-expanded", "false");
  await expect(node(/Phrase réécoutée/, 4)).toHaveCount(0);
  await group.focus();
  await page.keyboard.press("ArrowRight");
  await expect(node(/Phrase réécoutée/, 4)).toHaveCount(2);

  // Older runs are closed.
  await expect(node(/Analyse · Terminé/, 1)).toHaveAttribute("aria-expanded", "false");
  await expect(tree.getByText("view_frames")).toHaveCount(0);

  await page.getByRole("button", { name: "Voir le scénario" }).click();
  await expect(page.getByRole("button", { name: "Approuver et monter" })).toBeDisabled();
  await page.getByRole("button", { name: "Voir la progression" }).click();
  await expect(currentStep(page)).toContainText("Voix off");
});

test("shows relaunched runs as attempts of the same step", async ({ page }, testInfo) => {
  const failed = (id: string, kind: string, error: string) =>
    makeRun({ id, kind, status: "failed", stage: "failed", error });
  await mockProject(page, testInfo.outputPath("source.mp4"), [
    voiceRun(),
    failed("edit-1", "edit", "voice_timed_out"),
    planRun(),
    failed("plan-2", "plan", "model_connection_failed"),
    failed("plan-1", "plan", "planning_failed"),
  ]);
  await openProject(page);
  await page.getByRole("button", { name: "Activité de l’agent" }).click();

  const tree = page.getByRole("tree", { name: "Activité de l’agent" });
  const top = tree.locator('[role="treeitem"][aria-level="1"]');
  await expect(top).toHaveCount(2);
  await expect(top.nth(0)).toContainText("Analyse · Terminé 3 tentatives");
  await expect(top.nth(0)).toHaveAttribute("aria-expanded", "false");
  await expect(top.nth(1)).toContainText("Montage · En cours 2 tentatives");
  await expect(top.nth(1)).toHaveAttribute("aria-expanded", "true");

  // The latest attempt is open, the one that failed says why.
  const attempt = (number: number) =>
    tree.getByRole("treeitem", { name: new RegExp(`Tentative ${number}`) }).last();
  await expect(attempt(1)).toContainText("L’étape a dépassé sa durée maximale.");
  await expect(attempt(2)).toHaveAttribute("aria-expanded", "true");
  await expect(tree.getByText("Génération de la voix")).toBeVisible();

  await top.nth(0).focus();
  await page.keyboard.press("ArrowRight");
  await expect(tree.getByText(/^Tentative \d/)).toHaveCount(5);
  await expect(tree.getByText("Tentative 3 · Terminé")).toBeVisible();
});

test("waits for the approval of the scenario, then edits", async ({ page }, testInfo) => {
  const api = await mockProject(page, testInfo.outputPath("source.mp4"), [planRun()]);
  await openProject(page);

  await expect(page.getByRole("heading", { name: "Étape 1 sur 2" })).toBeVisible();
  expect(api.posted).toEqual([]);
  const end = page.getByRole("slider", { name: "Fin de l’étape" });
  await end.press("ArrowRight");
  await expect(end).toHaveAttribute("aria-valuenow", "8.1");
  await page.getByRole("button", { name: "Approuver et monter" }).click();

  await expect(currentStep(page)).toContainText("Scénario validé");
  expect(api.posted).toHaveLength(1);
  expect(api.posted[0]).toMatchObject({ kind: "edit", parent_id: PLAN });
  expect(api.posted[0].scenario).toMatchObject({ steps: [{ end: 8.1 }, { start: 8.1 }] });

  api.runs[0] = { ...api.runs[0], status: "succeeded", video_url: videoUrl() };
  await expect(page.getByLabel("Aperçu du tutoriel monté")).toBeVisible();
  await expect(page.getByRole("link", { name: "Télécharger le MP4" })).toHaveAttribute(
    "download",
  );

  // The scenario can still be changed, and approved again.
  await page.getByRole("button", { name: "Modifier le scénario" }).click();
  await expect(page.getByLabel("Chronologie du scénario")).toBeVisible();
  await page.getByRole("button", { name: "Revenir à la vidéo" }).click();
  await page.getByRole("radio", { name: "Source" }).click();
  await expect(page.getByLabel("Enregistrement source")).toBeVisible();
});

test("asks to rewrite the sentence that the voice cannot say", async ({
  page,
}, testInfo) => {
  const error = "voice_step_2_rejected";
  const api = await mockProject(page, testInfo.outputPath("source.mp4"), [
    { ...voiceRun(), status: "failed", stage: "failed", error },
    planRun(),
  ]);
  await openProject(page);
  await expect(page.getByText(/La voix prononce mal la phrase 2/).first()).toBeVisible();
  await page.getByRole("button", { name: "Corriger le scénario" }).click();

  // A sentence which is too short cannot even be sent.
  const approve = page.getByRole("button", { name: "Approuver et monter" });
  const spoken = page.getByRole("textbox", { name: "Voix off" });
  await spoken.fill("Cliquez sur « Close ».");
  await expect(page.getByText(/Au moins 5 mots/).first()).toBeVisible();
  await expect(page.getByText(/voix off de l’étape 1/)).toBeVisible();
  await expect(approve).toBeDisabled();
  await spoken.fill("Cliquez sur le bouton « Close ».");
  await expect(approve).toBeEnabled();
  expect(api.posted).toEqual([]);
});

test("corrects the introduction that the voice cannot say", async ({
  page,
}, testInfo) => {
  const scenario = {
    ...SCENARIO,
    intro: said("Dans ce tutoriel, vous allez installer 7-Zip."),
    outro: said("Vous savez maintenant installer 7-Zip."),
  };
  const api = await mockProject(page, testInfo.outputPath("source.mp4"), [
    {
      ...voiceRun(),
      scenario,
      status: "failed",
      stage: "failed",
      error: "voice_intro_rejected",
    },
    { ...planRun(), scenario },
  ]);
  await openProject(page);
  await expect(
    page.getByText(/La voix prononce mal la phrase d’introduction/).first(),
  ).toBeVisible();
  await page.getByRole("button", { name: "Corriger le scénario" }).click();

  const approve = page.getByRole("button", { name: "Approuver et monter" });
  const intro = page.getByRole("textbox", { name: "Introduction : voix off" });
  await intro.fill("Installez Sept Zip.");
  await expect(page.getByText(/voix off de l’introduction/)).toBeVisible();
  await expect(approve).toBeDisabled();
  await intro.fill("Dans ce tutoriel, vous allez installer Sept Zip.");
  await page
    .getByRole("textbox", { name: "Titre de la vidéo" })
    .fill("Installer 7-Zip vite");
  await approve.click();
  await expect.poll(() => api.posted.length).toBe(1);
  const sent = api.posted[0].scenario as Record<string, Record<string, unknown>>;
  expect(sent.title).toBe("Installer 7-Zip vite");
  expect(sent.intro.spoken).toBe("Dans ce tutoriel, vous allez installer Sept Zip.");
  expect(sent.outro).toEqual(scenario.outro);
});

test("explains a failure and retries the same edit", async ({ page }, testInfo) => {
  const failed = { ...voiceRun(), status: "failed", error: "voice_timed_out" };
  const api = await mockProject(page, testInfo.outputPath("source.mp4"), [
    failed,
    planRun(),
  ]);
  await openProject(page);

  await expect(page.getByText("Le montage a échoué").first()).toBeVisible();
  await expect(
    page.getByText("L’étape a dépassé sa durée maximale.").first(),
  ).toBeVisible();
  await expect(currentStep(page)).toContainText("Voix off");
  await page.getByRole("button", { name: "Voir le scénario" }).click();
  await expect(page.getByRole("button", { name: "Approuver et monter" })).toBeEnabled();
  await page.getByRole("button", { name: "Voir la progression" }).click();

  await page.getByRole("button", { name: "Relancer le montage" }).click();
  await expect(currentStep(page)).toContainText("Scénario validé");
  expect(api.posted).toEqual([{ kind: "edit", parent_id: PLAN, scenario: SCENARIO }]);
});

test("does not offer to retry a recording that is not accepted", async ({
  page,
}, testInfo) => {
  await mockProject(page, testInfo.outputPath("source.mp4"), [
    { ...planRun(), status: "failed", error: "unsupported_pilot_recording" },
  ]);
  await openProject(page);

  await expect(page.getByText("L’analyse a échoué").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Relancer l’analyse" })).toHaveCount(0);
  await page.getByRole("button", { name: "Choisir une autre vidéo" }).click();
  await expect(
    page.getByRole("heading", { name: "Nouveau tutoriel vidéo" }),
  ).toBeVisible();
});

test("keeps the text of a failed revision", async ({ page }, testInfo) => {
  const edit = { ...voiceRun(), status: "succeeded", video_url: videoUrl() };
  const api = await mockProject(page, testInfo.outputPath("source.mp4"), [
    edit,
    planRun(),
  ]);
  await openProject(page);

  await page.getByRole("button", { name: "Demander une retouche" }).click();
  await page.getByLabel("Que faut-il changer").fill("Titre plus haut");
  await page.getByRole("button", { name: "Appliquer la retouche" }).click();
  await expect(currentStep(page)).toContainText("Titres et zooms");
  await expect(page.getByText("Voix off")).toHaveCount(0);
  expect(api.posted[0]).toMatchObject({ kind: "revise", parent_id: EDIT });

  api.runs[0] = { ...api.runs[0], status: "failed", error: "overlays_failed" };
  await page.getByRole("button", { name: "Reformuler la retouche" }).click();
  await expect(page.getByLabel("Que faut-il changer")).toHaveValue("Titre plus haut");
});

function currentStep(page: Page) {
  return page.locator('[aria-current="step"]');
}

async function openProject(page: Page) {
  await page.addInitScript(
    (id) => localStorage.setItem("tutogen.projectId", id),
    PROJECT,
  );
  await page.goto("/");
}

/** Keeps the runs in memory: a POST adds one, and a test can change them. */
async function mockProject(page: Page, videoPath: string, runs: Run[]) {
  execFileSync("ffmpeg", [
    ...["-v", "error", "-y", "-f", "lavfi"],
    ...["-i", "testsrc=duration=20:size=320x180:rate=5", "-pix_fmt", "yuv420p"],
    videoPath,
  ]);
  const video = { contentType: "video/mp4", body: readFileSync(videoPath) };
  const posted: Posted[] = [];
  const base = `**/api/projects/${PROJECT}`;
  await page.route(`${base}/source`, (route) => route.fulfill(video));
  await page.route(`**${videoUrl()}`, (route) => route.fulfill(video));
  await page.route(`${base}/runs`, async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({ json: { runs } });
      return;
    }
    const input = route.request().postDataJSON() as Posted;
    posted.push(input);
    const run = makeRun({
      id: `new-${posted.length}`,
      status: "queued",
      stage: "queued",
      scenario: null,
      ...input,
    });
    runs.unshift(run);
    await route.fulfill({ status: 201, json: run });
  });
  return { runs, posted };
}

function videoUrl() {
  return `/api/projects/${PROJECT}/runs/${EDIT}/video`;
}

function makeRun(values: Run): Run {
  return {
    events: [],
    video_url: null,
    error: null,
    parent_id: null,
    estimated_dollars: null,
    ...values,
  };
}

function planRun(): Run {
  return makeRun({
    id: PLAN,
    kind: "plan",
    status: "succeeded",
    stage: "completed",
    scenario: SCENARIO,
    events: [
      event("planning", "stage:planning", 300),
      toolEvent("planning", "view_frames", 260, 1200),
    ],
  });
}

function voiceRun(): Run {
  return makeRun({
    id: EDIT,
    kind: "edit",
    status: "running",
    stage: "voice",
    parent_id: PLAN,
    scenario: SCENARIO,
    events: [
      event("planning", "stage:planning", 95),
      event("voice", "stage:voice", 91),
      toolEvent("voice", "bash", 60, 30000, "1-1"),
      toolEvent("voice", "listen", 25, 1500, "2-1"),
      toolEvent("voice", "listen", 20, 1500, "2-2"),
      event("voice", "step:1/2", 5),
    ],
  });
}

function event(stage: string, message: string, secondsAgo: number) {
  return { stage, message, at: new Date(Date.now() - secondsAgo * 1000).toISOString() };
}

function toolEvent(
  stage: string,
  name: string,
  secondsAgo: number,
  elapsed: number,
  call = "1-1",
) {
  return {
    ...event(stage, `tool:${name}`, secondsAgo),
    tool: { id: `${stage}:${call}`, name, status: "succeeded", elapsed_ms: elapsed },
  };
}

function said(text: string) {
  return { narration: text, spoken: text };
}
