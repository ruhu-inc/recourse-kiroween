import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev only: where the API runs. A second local copy of the app (for example a
// branch checked out beside the main one) can point at its own API.
const api = process.env.RECOURSE_API_PROXY ?? "http://localhost:8099";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // Dev: proxy API calls to the FastAPI backend.
      "/v1": api,
      "/healthz": api,
      "/readyz": api,
      // Public profile pages are served by the API (Firebase Hosting rewrites
      // /@** in production). Vite's own /@vite, /@fs, /@id and /@react-refresh
      // paths are left alone.
      "^/@(?!vite/|fs/|id/|react-refresh)[a-z]": api,
    },
  },
});
