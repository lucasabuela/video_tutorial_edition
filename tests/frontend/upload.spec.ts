import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { appendFileSync, readdirSync, readFileSync, rmSync, statSync } from "node:fs";
import { join } from "node:path";

import { expect, type Page, test } from "@playwright/test";

import { startRelay } from "./relay";
import { APP_PORT, RELAY_PORT, UPLOAD_DIR } from "./settings";

const VIDEO_PADDING_BYTES = 8 * 1024 * 1024;
const SLOW_UPLOAD_BYTES_PER_SECOND = 1024 * 1024;

test.beforeEach(async ({ page }) => {
  for (const name of storedFiles()) rmSync(join(UPLOAD_DIR, name));
  await page.goto("/");
});

test("uploads a video without changing it", async ({ page }, testInfo) => {
  const video = makeVideo(testInfo.outputPath("video.mp4"));

  await sendFile(page, video);

  // Only shown if the response contains a project ID.
  await expectAnalysis(page);
  expectOnlyStoredFile(video);
});

test("explains why a fake MP4 is rejected", async ({ page }) => {
  await sendFile(page, {
    name: "fake.mp4",
    mimeType: "video/mp4",
    buffer: Buffer.from("not a video"),
  });

  await expect(
    shownText(page, "Ce fichier n’est pas une vidéo MP4 valide."),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Réessayer l’envoi" })).toBeDisabled();
  expect(storedFiles()).toEqual([]);
});

for (const [code, message] of [
  [
    "database_unavailable",
    "La base de données est indisponible. Réessayez dans quelques instants.",
  ],
  [
    "upload_result_unknown",
    "La vidéo a peut-être été enregistrée. Un nouvel envoi pourrait créer un doublon.",
  ],
]) {
  // The Python tests check when the API sends these errors.
  test(`explains the ${code} error`, async ({ page }, testInfo) => {
    await page.route("**/api/recordings", (route) =>
      route.fulfill({ status: 503, json: { code } }),
    );

    await sendFile(page, makeVideo(testInfo.outputPath("video.mp4")));

    await expect(shownText(page, message)).toBeVisible();
    await expect(page.getByRole("button", { name: "Réessayer l’envoi" })).toBeVisible();
  });
}

test("removes the partial file when the upload is cancelled", async ({
  page,
}, testInfo) => {
  const video = makeVideo(testInfo.outputPath("video.mp4"));
  await limitUploadSpeed(page);

  await sendFile(page, video);
  await waitForPartialFile();
  await page.getByRole("button", { name: "Annuler l’envoi" }).click();

  await expect(shownText(page, "Envoi annulé.")).toBeVisible();
  await expect.poll(storedFiles).toEqual([]);
});

test("can retry after the connection is lost", async ({ page }, testInfo) => {
  const video = makeVideo(testInfo.outputPath("video.mp4"));
  const relay = await startRelay(RELAY_PORT, APP_PORT);
  try {
    await page.goto(`http://localhost:${RELAY_PORT}`);
    const removeSpeedLimit = await limitUploadSpeed(page);

    await sendFile(page, video);
    await waitForPartialFile();
    relay.cut();

    await expect(
      shownText(page, "La connexion au serveur a été interrompue."),
    ).toBeVisible();
    await expect.poll(storedFiles).toEqual([]);

    relay.restore();
    await removeSpeedLimit();
    await page.getByRole("button", { name: "Réessayer l’envoi" }).click();

    await expectAnalysis(page);
    expectOnlyStoredFile(video);
  } finally {
    await relay.close();
  }
});

type FileToSend = Parameters<ReturnType<Page["getByLabel"]>["setInputFiles"]>[0];

async function sendFile(page: Page, file: FileToSend) {
  await page.locator('input[type="file"]').setInputFiles(file);
  await page.getByRole("button", { name: "Lancer l’analyse" }).click();
}

/** Astryx also copies messages into a hidden live region, for screen readers. */
function shownText(page: Page, text: string) {
  return page.locator("form").getByText(text);
}

async function expectAnalysis(page: Page) {
  await expect(page.locator('[aria-current="step"]')).toContainText(
    "Analyse et scénario",
  );
}

/** Creates a valid video, large enough for a slow upload to be interrupted. */
function makeVideo(path: string): string {
  execFileSync("ffmpeg", [
    ...["-v", "error", "-y"],
    ...["-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=10"],
    ...["-f", "lavfi", "-i", "sine=duration=1"],
    path,
  ]);
  // MP4 readers skip "free" boxes: a 4-byte size, the type, then any content.
  const padding = Buffer.alloc(VIDEO_PADDING_BYTES);
  padding.writeUInt32BE(padding.length, 0);
  padding.write("free", 4, "ascii");
  appendFileSync(path, padding);
  return path;
}

/** Slows uploads down and returns a function that removes the limit. */
async function limitUploadSpeed(page: Page) {
  const session = await page.context().newCDPSession(page);
  await session.send("Network.enable");
  const setSpeed = (bytesPerSecond: number) =>
    session.send("Network.emulateNetworkConditions", {
      offline: false,
      latency: 0,
      downloadThroughput: -1,
      uploadThroughput: bytesPerSecond,
    });
  await setSpeed(SLOW_UPLOAD_BYTES_PER_SECOND);
  return () => setSpeed(-1);
}

/** Waits until the server has written data, so that the upload is in progress. */
async function waitForPartialFile() {
  await expect
    .poll(() =>
      storedFiles().some(
        (name) => name.endsWith(".part") && statSync(join(UPLOAD_DIR, name)).size > 0,
      ),
    )
    .toBe(true);
}

function expectOnlyStoredFile(original: string) {
  const files = storedFiles();
  expect(files).toEqual([expect.stringMatching(/^[0-9a-f-]{36}\.mp4$/)]);
  expect(sha256(join(UPLOAD_DIR, files[0]))).toBe(sha256(original));
}

function storedFiles(): string[] {
  return readdirSync(UPLOAD_DIR);
}

function sha256(path: string): string {
  return createHash("sha256").update(readFileSync(path)).digest("hex");
}
