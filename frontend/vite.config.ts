import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    // The API only accepts this port, so Vite must not switch to another one.
    port: 5173,
    strictPort: true,
    // By default, Vite lets other local services read responses, including the API's.
    cors: false,
    // In development, the frontend and the API share one address, as in production.
    proxy: { "/api": process.env.TUTOGEN_API_URL ?? "http://127.0.0.1:8000" },
  },
});
