import { cp, mkdir, rm } from "node:fs/promises";
import { build } from "esbuild";

await rm("dist", { recursive: true, force: true });
await mkdir("dist");
await build({
  entryPoints: { main: "src/main.ts" },
  outdir: "dist",
  bundle: true,
  format: "esm",
  splitting: true,
  minify: true,
  target: "chrome130",
  jsx: "automatic",
  conditions: ["production"],
  define: { "process.env.NODE_ENV": '"production"', "process.env.IS_PREACT": '"false"' },
  loader: { ".woff2": "file", ".woff": "file", ".ttf": "file", ".svg": "dataurl", ".png": "dataurl" },
  logLevel: "warning",
});
const copies = {
  "src/index.html": "index.html",
  "src/capture.worklet.js": "capture.worklet.js",
  "src/playback.worklet.js": "playback.worklet.js",
  // Kept apart from our bundle, so that scan.mjs can check what our own code calls.
  "node_modules/lib-jitsi-meet/dist/umd/lib-jitsi-meet.min.js": "lib-jitsi-meet.min.js",
  "node_modules/@jitsi/excalidraw/dist/prod/fonts": "fonts",
};
await Promise.all(Object.entries(copies).map(([from, to]) => cp(from, `dist/${to}`, { recursive: true })));
