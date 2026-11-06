// Vercel accepts 0 (skip) or 1 (build), including archive/API deployments
// without Git metadata. Skip only when a valid comparison proves no changes.
import { spawnSync } from "node:child_process";

const previous = process.env.VERCEL_GIT_PREVIOUS_SHA;
const current = process.env.VERCEL_GIT_COMMIT_SHA;
if (!previous || !current) process.exit(1);
const result = spawnSync(
  "git",
  ["diff", "--quiet", previous, current, "--", "."],
  {
    stdio: "ignore",
  },
);
process.exit(result.status === 0 ? 0 : 1);
