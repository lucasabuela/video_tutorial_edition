import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    // In development, the frontend and the API share one address, as in production.
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
