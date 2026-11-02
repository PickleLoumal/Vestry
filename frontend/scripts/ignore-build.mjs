// Vercel: 0 skips, 1 builds. Missing Git history must still build (e.g. CLI).
import { spawnSync } from 'node:child_process'

const previous = process.env.VERCEL_GIT_PREVIOUS_SHA
const current = process.env.VERCEL_GIT_COMMIT_SHA
if (!previous || !current) process.exit(1)
const result = spawnSync('git', ['diff', '--quiet', previous, current, '--',
  '.', '../packages', '../vestry/runtime/plugins', '../.vercelignore',
], { stdio: 'ignore' })
process.exit(result.status === 0 ? 0 : 1)
