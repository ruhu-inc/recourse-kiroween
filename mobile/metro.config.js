// Metro for the Recourse app. The app shares TypeScript source with the web
// app from ../packages (no npm workspaces), so Metro must watch those folders
// and resolve their npm imports from this app's node_modules.
// https://docs.expo.dev/guides/customizing-metro
const { getDefaultConfig } = require("expo/metro-config");
const path = require("path");

const projectRoot = __dirname;
const repoRoot = path.resolve(projectRoot, "..");

const config = getDefaultConfig(projectRoot);

config.watchFolders = [
  path.resolve(repoRoot, "packages/core/src"),
  path.resolve(repoRoot, "packages/tokens/src"),
];
config.resolver.nodeModulesPaths = [path.resolve(projectRoot, "node_modules")];

module.exports = config;
