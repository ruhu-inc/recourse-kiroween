import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // Dev: proxy API calls to the FastAPI backend.
      "/v1": "http://localhost:8099",
      "/healthz": "http://localhost:8099",
      "/readyz": "http://localhost:8099",
      // Public profile pages are served by the API (Firebase Hosting rewrites
      // /@** in production). Vite's own /@vite, /@fs, /@id and /@react-refresh
      // paths are left alone.
      "^/@(?!vite/|fs/|id/|react-refresh)[a-z]": "http://localhost:8099",
    },
  },
});
