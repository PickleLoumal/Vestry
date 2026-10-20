import { useEffect } from 'react'

const reported = new Set<string>()

/** Observation only: never gates rendering, requests, or authentication. */
export function reportStartupPhase(phase: string) {
  if (reported.has(phase) || !window.vestryDesktop?.reportStartupPhase) return
  reported.add(phase)
  void window.vestryDesktop.reportStartupPhase(phase, performance.now()).catch(() => {})
}

export function useStartupPhase(phase: string, ready = true) {
  useEffect(() => { if (ready) reportStartupPhase(phase) }, [phase, ready])
}
