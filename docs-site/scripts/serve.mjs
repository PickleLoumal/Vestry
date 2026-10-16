import { glob } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const builds = [];
for await (const path of glob("build/server/**/index.js")) builds.push(path);
if (builds.length !== 1) {
  throw new Error(
    "Expected one production server build. Run npm run build before npm start.",
  );
}

const cli = new URL(
  "./bin.js",
  import.meta.resolve("@react-router/serve/package.json"),
);
process.argv = [
  process.execPath,
  fileURLToPath(cli),
  builds[0],
  ...process.argv.slice(2),
];
await import(cli.href);
