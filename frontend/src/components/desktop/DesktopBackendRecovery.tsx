import { Button } from '@/components/ui/Button'
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { captureTelemetryError } from '@/lib/telemetry'
import type { DesktopBackendStatus } from '@/types/vestry-desktop'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'

/** Keep the app mounted so recovery preserves forms and the current route. */
export function DesktopBackendRecovery() {
  const desktop = window.vestryDesktop
  const queryClient = useQueryClient()
  const [status, setStatus] = useState<DesktopBackendStatus | null>(null)
  const [restarting, setRestarting] = useState(false)
  const [error, setError] = useState(false)
  const current = useRef<DesktopBackendStatus | null>(null)
  const active = useRef(false)
  const inFlight = useRef(false)
  const revision = useRef(0)

  const reportFailure = useCallback((cause: unknown, code: string) => {
    if (!active.current) return
    setError(true)
    captureTelemetryError(cause, code)
  }, [])

  const applyStatus = useCallback(
    (incoming: DesktopBackendStatus) => {
      if (!active.current) return
      const previous = current.current
      current.current = incoming
      setStatus(incoming)
      if (incoming.state === 'ready') {
        setError(false)
        if (previous && previous.state !== 'ready') {
          // Refresh reads only; a failed write may already have committed.
          void queryClient.invalidateQueries()
        }
      }
    },
    [queryClient]
  )

  useEffect(() => {
    if (!desktop?.onBackendEvent || !desktop.getBackendStatus) return
    active.current = true
    const initialRevision = revision.current
    const unsubscribe = desktop.onBackendEvent((incoming) => {
      revision.current += 1
      applyStatus(incoming)
    })
    let disposed = false
    void desktop
      .getBackendStatus()
      .then((incoming) => {
        if (!disposed && revision.current === initialRevision && incoming) applyStatus(incoming)
      })
      .catch((cause) => {
        if (!disposed && revision.current === initialRevision) {
          reportFailure(cause, 'desktop_backend_status_failed')
        }
      })
    return () => {
      disposed = true
      active.current = false
      unsubscribe()
    }
  }, [desktop, applyStatus, reportFailure])

  const restart = async () => {
    if (!desktop || inFlight.current) return
    inFlight.current = true
    setRestarting(true)
    setError(false)
    const initialRevision = revision.current
    try {
      const incoming = await desktop.restartBackend()
      if (!active.current) return
      if (revision.current === initialRevision && incoming) applyStatus(incoming)
      if (incoming?.state !== 'ready') throw new Error('Backend did not become ready')
    } catch (cause) {
      reportFailure(cause, 'desktop_backend_restart_failed')
    } finally {
      inFlight.current = false
      if (active.current) setRestarting(false)
    }
  }

  const busy = restarting || (status?.state === 'starting' && !error)
  const open = !!desktop && (error || restarting || (status !== null && status.state !== 'ready'))
  return (
    <AlertDialog open={open}>
      <AlertDialogContent onEscapeKeyDown={(event) => event.preventDefault()}>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {busy ? 'Reconnecting to Vestry…' : 'Vestry needs to reconnect'}
          </AlertDialogTitle>
          <AlertDialogDescription>
            {error
              ? 'Could not reconnect. Try again, or quit and reopen Vestry if the problem continues.'
              : 'Vestry’s connection was interrupted. Reconnect to continue.'}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <Button disabled={busy} onClick={() => void restart()}>
            {busy ? 'Reconnecting…' : 'Reconnect'}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
