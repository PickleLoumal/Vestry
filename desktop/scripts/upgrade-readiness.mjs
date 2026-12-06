// The published app owns startup. Only its versioned /ready response admits the upgrade.
import fs from 'node:fs'
import { setTimeout as delay } from 'node:timers/promises'

export async function waitForBaseline({ ready, version, child, logFile, idleMs = 120_000, pollMs = 300 }) {
  const seen = new Set()
  let milestone = 'launch'
  let deadline = performance.now() + idleMs
  let logSize = 0
  while (true) {
    const status = await ready()
    if (child.exitCode !== null || child.signalCode !== null) {
      throw new Error(`Baseline exited during ${milestone}; inspect full-electron.log and home/logs/vestry-backend.log`)
    }
    if (status?.desktop_build_id === version) return
    const size = fs.statSync(logFile, { throwIfNoEntry: false })?.size ?? 0
    if (size !== logSize) {
      logSize = size
      const log = fs.readFileSync(logFile, 'utf8')
      for (const match of log.matchAll(/VESTRY_DESKTOP_STAGE stage=(\w+)|Running upgrade [^\n]*? -> ([\w]+),/g)) {
        const next = match[1] ?? match[2]
        if (seen.has(next)) continue
        seen.add(next)
        milestone = next
        deadline = performance.now() + idleMs
      }
    }
    if (performance.now() >= deadline) {
      throw new Error(`Baseline ${version} did not become ready; last startup milestone: ${milestone}`)
    }
    await delay(pollMs)
  }
}
