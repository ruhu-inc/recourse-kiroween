import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig, searchForWorkspaceRoot, type Connect, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// Code shared with the mobile apps (API client, types, pure logic) lives in
// packages/core and is imported as @recourse/core/<module>.
const core = fileURLToPath(new URL("../packages/core/src", import.meta.url));

// Dev only: where the API runs. A second local copy of the app (for example a
// branch checked out beside the main one) can point at its own API.
const api = process.env.RECOURSE_API_PROXY ?? "http://localhost:8099";

// The policy pages are static folders in public/ (privacy-policy/index.html).
// Hosting serves a folder's index.html; the dev and preview servers would send
// the app instead, so /privacy-policy/ opened the chat (manual test G3).
const publicDir = fileURLToPath(new URL("./public", import.meta.url));
const folderIndex: Connect.NextHandleFunction = (req, _res, next) => {
  const [path, query] = (req.url ?? "").split("?", 2);
  if (/^\/[a-z0-9-]+\/?$/.test(path)) {
    const folder = path.replace(/\/$/, "");
    if (existsSync(`${publicDir}${folder}/index.html`)) {
      req.url = `${folder}/index.html${query ? `?${query}` : ""}`;
    }
  }
  next();
};
const publicFolderPages: Plugin = {
  name: "recourse-public-folder-pages",
  configureServer(server) { server.middlewares.use(folderIndex); },
  configurePreviewServer(server) { server.middlewares.use(folderIndex); },
};

export default defineConfig({
  plugins: [publicFolderPages, react()],
  resolve: { alias: { "@recourse/core": core } },
  server: {
    port: 5173,
    // Let the dev server read the shared core outside this folder, as well as
    // everything it reads by default.
    fs: { allow: [searchForWorkspaceRoot(process.cwd()), core] },
    proxy: {
      // Dev: proxy API calls to the FastAPI backend.
      "/v1": api,
      "/health": api,
      "/ready": api,
      // Public profile pages are served by the API (Firebase Hosting rewrites
      // /@** in production). Vite's own /@vite, /@fs, /@id and /@react-refresh
      // paths are left alone.
      "^/@(?!vite/|fs/|id/|react-refresh)[a-z]": api,
    },
  },
});
