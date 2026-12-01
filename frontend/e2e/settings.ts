import { fileURLToPath } from "node:url";

/** Only used by these tests, which empty it. */
export const UPLOAD_DIR = fileURLToPath(new URL(".tmp/uploads", import.meta.url));

// Not the development ports, so tests never use a running development server.
export const API_PORT = 8001;
export const APP_PORT = 5174;
export const RELAY_PORT = 5175;
