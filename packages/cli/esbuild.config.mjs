import { build } from "esbuild";

await build({
  entryPoints: ["src/index.tsx"],
  outfile: "dist/vestry.js",
  bundle: true,
  packages: "external",
  platform: "node",
  target: "node20",
  format: "esm",
  sourcemap: true,
  banner: {
    js: "#!/usr/bin/env node"
  },
  external: ["fsevents"]
});
