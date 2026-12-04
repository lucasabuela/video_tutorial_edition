import { defineConfig, devices } from "@playwright/test";

import { API_PORT, APP_PORT, DATABASE_URL, RELAY_PORT, UPLOAD_DIR } from "./settings";

const API_URL = `http://127.0.0.1:${API_PORT}`;
const APP_URL = `http://localhost:${APP_PORT}`;

export default defineConfig({
  // The tests share one API and one upload directory.
  workers: 1,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: { baseURL: APP_URL, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command:
        "uv run --no-sync python -m tests.reset_database && " +
        `uv run --no-sync uvicorn backend.api.main:app --port ${API_PORT}`,
      cwd: "../..",
      url: `${API_URL}/api/health`,
      reuseExistingServer: false,
      env: {
        // The tests must never use the settings in backend/.env.
        PYTHON_DOTENV_DISABLED: "1",
        TUTOGEN_DATABASE_URL: DATABASE_URL,
        TUTOGEN_UPLOAD_DIR: UPLOAD_DIR,
        TUTOGEN_ALLOWED_ORIGINS: `${APP_URL},http://localhost:${RELAY_PORT}`,
      },
    },
    {
      // Tests the built frontend. Vite also refuses to run two development servers.
      command: `npm run build && npx vite preview --port ${APP_PORT}`,
      cwd: "../../frontend",
      url: APP_URL,
      reuseExistingServer: false,
      env: { TUTOGEN_API_URL: API_URL },
    },
  ],
});
