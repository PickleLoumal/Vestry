import { useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { reportStartupPhase } from './startupTiming'

/** After route commit, observe first-view data and a responsive renderer task.
 * Active queries only: prefetches and disabled queries never hold this marker.
 * This component has no render output and cannot change the app's admission.
 */
export function DesktopInteractiveTiming() {
  const client = useQueryClient()
  useEffect(() => {
    if (!window.vestryDesktop?.reportStartupPhase) return
    reportStartupPhase('route_committed')
    let frame = 0
    let nextFrame = 0
    let complete = false
    let channel: MessageChannel | undefined
    const schedule = () => {
      if (complete) return
      cancelAnimationFrame(frame)
      cancelAnimationFrame(nextFrame)
      channel?.port1.close()
      channel?.port2.close()
      const active = client.getQueryCache().getAll().filter(query => query.isActive() && query.meta?.startupCritical !== false)
      if (active.some(query => query.state.fetchStatus !== 'idle')) return
      if (active.some(query => query.state.status === 'error')) {
        reportStartupPhase('first_screen_error')
        return
      }
      frame = requestAnimationFrame(() => {
        nextFrame = requestAnimationFrame(() => {
          channel = new MessageChannel()
          channel.port1.onmessage = () => {
            complete = true
            reportStartupPhase('first_screen_interactive')
            channel?.port1.close()
            channel?.port2.close()
          }
          channel.port2.postMessage(null)
        })
      })
    }
    const unsubscribe = client.getQueryCache().subscribe(schedule)
    schedule()
    return () => {
      unsubscribe()
      cancelAnimationFrame(frame)
      cancelAnimationFrame(nextFrame)
      channel?.port1.close()
      channel?.port2.close()
    }
  }, [client])
  return null
}
