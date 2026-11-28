import { fileURLToPath } from "node:url";
import { defineConfig, searchForWorkspaceRoot } from "vite";
import react from "@vitejs/plugin-react";

// Code shared with the mobile apps (API client, types, pure logic) lives in
// packages/core and is imported as @recourse/core/<module>.
const core = fileURLToPath(new URL("../packages/core/src", import.meta.url));

// Dev only: where the API runs. A second local copy of the app (for example a
// branch checked out beside the main one) can point at its own API.
const api = process.env.RECOURSE_API_PROXY ?? "http://localhost:8099";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@recourse/core": core } },
  server: {
    port: 5173,
    // Let the dev server read the shared core outside this folder, as well as
    // everything it reads by default.
    fs: { allow: [searchForWorkspaceRoot(process.cwd()), core] },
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
