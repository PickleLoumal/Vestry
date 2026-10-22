import type { DesktopUpdateStatus } from '@/types/vestry-desktop'
import { useEffect, useState } from 'react'

function newerStatus(
  current: DesktopUpdateStatus | null,
  incoming: DesktopUpdateStatus
): DesktopUpdateStatus {
  return current && current.sequence > incoming.sequence ? current : incoming
}

export function DesktopUpdateProgress() {
  const desktopApi = window.vestryDesktop
  const [status, setStatus] = useState<DesktopUpdateStatus | null>(null)

  useEffect(() => {
    if (!desktopApi?.getUpdateStatus || !desktopApi.onUpdateStatus) return

    let active = true
    const applyStatus = (incoming: DesktopUpdateStatus) => {
      if (active) setStatus((current) => newerStatus(current, incoming))
    }
    const unsubscribe = desktopApi.onUpdateStatus(applyStatus)
    void desktopApi
      .getUpdateStatus()
      .then(applyStatus)
      .catch(() => undefined)

    return () => {
      active = false
      unsubscribe()
    }
  }, [desktopApi])

  return <DesktopUpdateProgressView status={status} />
}

export function DesktopUpdateProgressView({
  status,
}: {
  status: DesktopUpdateStatus | null
}) {
  if (status?.phase === 'draining' || status?.phase === 'handing-off')
    return (
      <aside
        aria-live="polite"
        className="fixed bottom-5 right-5 z-[500] rounded-2xl border border-border bg-background px-4 py-3 shadow-lg"
      >
        <p className="text-sm">
          {status.phase === 'draining'
            ? 'Finishing current work before restarting…'
            : 'Restarting Vestry…'}
        </p>
      </aside>
    )
  if (status?.phase === 'ready')
    return (
      <aside
        aria-live="polite"
        className="fixed bottom-5 right-5 z-[500] rounded-2xl border border-border bg-background px-4 py-3 shadow-lg"
      >
        <p className="text-sm">Vestry {status.version} will update when you quit.</p>
        <button
          type="button"
          className="mt-2 text-sm font-medium underline"
          onClick={() => {
            void window.vestryDesktop?.installUpdate().catch(() => undefined)
          }}
        >
          Restart to Update
        </button>
      </aside>
    )
  if (status?.phase !== 'downloading') return null
  const percent = Math.round(status.percent)

  return (
    <aside
      aria-live="polite"
      className="pointer-events-none fixed bottom-5 right-5 z-[500] w-[min(22rem,calc(100vw-2rem))] rounded-2xl border border-border bg-background/95 px-4 py-3.5 shadow-[0_12px_36px_rgba(0,0,0,calc(0.12*var(--shadow-strength)))] backdrop-blur-xl"
    >
      <div className="flex items-baseline justify-between gap-4">
        <p className="text-sm font-medium tracking-[-0.01em] text-foreground">
          Downloading Vestry {status.version}
        </p>
        <span className="text-xs font-medium tabular-nums text-muted-foreground">{percent}%</span>
      </div>
      <div
        role="progressbar"
        aria-label={`Downloading Vestry ${status.version}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        tabIndex={0}
        className="mt-3 h-1.5 overflow-hidden rounded-full bg-muted"
      >
        <div
          className="h-full rounded-full bg-primary transition-[width] duration-300 ease-out"
          style={{ width: `${percent}%` }}
        />
      </div>
      <p className="mt-2 text-xs leading-5 text-muted-foreground">
        You can keep using Vestry while the signed update downloads.
      </p>
    </aside>
  )
}
