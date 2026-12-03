import { captureTelemetryError } from '@/lib/telemetry'
import { observedBackendState, setObservedBackendState } from '@/lib/apiFailureReporting'
import type { DesktopBackendStatus } from '@/types/vestry-desktop'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'

/** Refresh reads after a backend restart without interrupting the current page. */
export function DesktopBackendBridge() {
  const desktop = window.vestryDesktop
  const queryClient = useQueryClient()

  useEffect(() => {
    if (!desktop) return
    let receivedEvent = false
    let disposed = false

    const applyStatus = (incoming: DesktopBackendStatus) => {
      const previous = observedBackendState
      setObservedBackendState(incoming.state)
      if (incoming.state === 'ready' && previous !== undefined && previous !== 'ready') {
        // A failed write may already have committed; only refresh reads.
        void queryClient.invalidateQueries()
      }
    }

    const unsubscribe = desktop.onBackendEvent((incoming) => {
      receivedEvent = true
      applyStatus(incoming)
    })
    void desktop
      .getBackendStatus()
      .then((incoming) => {
        if (!disposed && !receivedEvent && incoming) applyStatus(incoming)
      })
      .catch((cause) => {
        if (!disposed) captureTelemetryError(cause, 'desktop_backend_status_failed')
      })

    return () => {
      disposed = true
      unsubscribe()
      setObservedBackendState(undefined)
    }
  }, [desktop, queryClient])

  return null
}
