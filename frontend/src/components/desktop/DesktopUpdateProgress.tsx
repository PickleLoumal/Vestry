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
  if (status?.phase !== 'downloading') return null
  const percent = Math.round(status.percent)

  return (
    <aside
      aria-live="polite"
      className="pointer-events-none fixed bottom-5 right-5 z-[500] w-[min(22rem,calc(100vw-2rem))] rounded-2xl border border-zinc-200 bg-white/95 px-4 py-3.5 shadow-[0_12px_36px_rgba(0,0,0,0.12)] backdrop-blur-xl"
    >
      <div className="flex items-baseline justify-between gap-4">
        <p className="text-sm font-medium tracking-[-0.01em] text-zinc-900">
          Downloading Vestry {status.version}
        </p>
        <span className="text-xs font-medium tabular-nums text-zinc-500">{percent}%</span>
      </div>
      <div
        role="progressbar"
        aria-label={`Downloading Vestry ${status.version}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        tabIndex={0}
        className="mt-3 h-1.5 overflow-hidden rounded-full bg-zinc-100"
      >
        <div
          className="h-full rounded-full bg-zinc-700 transition-[width] duration-300 ease-out"
          style={{ width: `${percent}%` }}
        />
      </div>
      <p className="mt-2 text-xs leading-5 text-zinc-500">
        You can keep using Vestry while the signed update downloads.
      </p>
    </aside>
  )
}
