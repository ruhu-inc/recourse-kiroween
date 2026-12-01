import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import ts from "typescript";

const require = createRequire(import.meta.url);
const CORE = "@recourse/core/";

// Transpile a TypeScript source and evaluate it as CommonJS. With the default
// resolver, relative imports of other .ts/.tsx sources are loaded the same way,
// so a component can share small helpers without each test stubbing them.
export function loadSource(path, resolve = require) {
  const url = new URL(path, import.meta.url);
  const source = readFileSync(url, "utf8");
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX },
  });
  const loadRelative = (id) => {
    for (const ext of [".ts", ".tsx"]) {
      const candidate = new URL(id + ext, url);
      if (existsSync(candidate)) return loadSource(candidate.href);
    }
    return undefined;
  };
  // A test's resolver can stub any import; whatever it leaves to Node's require
  // and is a relative TypeScript source is loaded from the source tree instead.
  const localRequire = (id) => {
    // Stylesheets have no exports; Vite bundles them, the tests ignore them.
    if (id.endsWith(".css")) return {};
    // The shared core is TypeScript source too (packages/core/src).
    if (id.startsWith(CORE)) {
      try { return resolve(id); } catch { /* not stubbed: load the source */ }
      return loadSource(new URL(`../../packages/core/src/${id.slice(CORE.length)}.ts`, import.meta.url).href);
    }
    if (!id.startsWith(".")) return resolve(id);
    if (resolve === require) return loadRelative(id) ?? resolve(id);
    try {
      return resolve(id);
    } catch (error) {
      const local = loadRelative(id);
      if (local) return local;
      throw error;
    }
  };
  const module = { exports: {} };
  new Function("require", "module", "exports", outputText)(localRequire, module, module.exports);
  return module.exports;
}
