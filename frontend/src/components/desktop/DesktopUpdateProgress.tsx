import { VestryIcon } from '@/components/icons/VestryIcon'
import { Button } from '@/components/ui/Button'
import type { DesktopUpdateStatus } from '@/types/vestry-desktop'
import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'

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
    if (desktopApi?.nativeUpdateUI || !desktopApi?.getUpdateStatus || !desktopApi.onUpdateStatus)
      return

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

const UPDATE_TOAST_ID = 'desktop-update'

const UPDATE_TOAST_OPTIONS = {
  id: UPDATE_TOAST_ID,
  position: 'bottom-left' as const,
  duration: Number.POSITIVE_INFINITY,
  action: undefined,
  cancel: undefined,
  onDismiss: undefined,
  icon: undefined,
}

function showUpdatePrompt(onInstall: () => void, onLater: () => void) {
  toast('New Version is available', {
    ...UPDATE_TOAST_OPTIONS,
    onDismiss: onLater,
    icon: (
      <VestryIcon
        name="gifts"
        usage="category"
        mode="multicolor"
        respectPreference={false}
        size={18}
      />
    ),
    description: undefined,
    action: (
      <Button size="xs" onClick={onInstall}>
        Install
      </Button>
    ),
    cancel: (
      <Button size="xs" variant="outline" onClick={onLater}>
        Later
      </Button>
    ),
  })
}

export function DesktopUpdateProgressView({
  status,
}: {
  status: DesktopUpdateStatus | null
}) {
  const deferredVersions = useRef(new Set<string>())
  const requestedVersion = useRef<string | null>(null)
  const installing = useRef(false)

  const showFailure = useCallback(() => {
    requestedVersion.current = null
    installing.current = false
    toast.error('Could not update Vestry', {
      ...UPDATE_TOAST_OPTIONS,
      description: 'Please try again from Settings → General → Updates.',
    })
  }, [])
  const install = useCallback(() => {
    const desktop = window.vestryDesktop
    if (!desktop || installing.current) return
    installing.current = true
    requestedVersion.current = null
    toast('Preparing to restart Vestry…', { ...UPDATE_TOAST_OPTIONS, description: undefined })
    void desktop
      .installUpdate()
      .catch(showFailure)
      .finally(() => {
        installing.current = false
      })
  }, [showFailure])
  const requestInstall = useCallback(() => {
    if (!status || !('version' in status)) return
    if (status.phase === 'ready') return install()
    if (requestedVersion.current === status.version) return
    requestedVersion.current = status.version
    void window.vestryDesktop?.checkForUpdates().catch(showFailure)
  }, [status, install, showFailure])

  useEffect(
    () => () => {
      toast.dismiss(UPDATE_TOAST_ID)
    },
    []
  )

  useEffect(
    function syncUpdateNotification() {
      if (!status) return
      switch (status.phase) {
        case 'idle':
        case 'checking':
          requestedVersion.current = null
          toast.dismiss(UPDATE_TOAST_ID)
          return
        case 'downloading':
        case 'staging':
          toast.dismiss(UPDATE_TOAST_ID)
          return
        case 'failed':
          showFailure()
          return
      }
      const { version, phase } = status
      if (phase === 'ready' && requestedVersion.current === version) {
        install()
        return
      }
      if (phase === 'draining' || phase === 'handing-off') {
        toast(
          phase === 'draining' ? 'Finishing current work before restarting…' : 'Restarting Vestry…',
          {
            ...UPDATE_TOAST_OPTIONS,
            description: undefined,
          }
        )
        return
      }
      if (deferredVersions.current.has(version)) {
        toast.dismiss(UPDATE_TOAST_ID)
        return
      }
      // Sonner also calls onDismiss for programmatic dismissal. Invalidate
      // this prompt on a phase transition so hiding it never means "Later".
      let promptActive = true
      const later = () => {
        if (!promptActive) return
        promptActive = false
        deferredVersions.current.add(version)
        requestedVersion.current = null
        toast.dismiss(UPDATE_TOAST_ID)
      }
      showUpdatePrompt(requestInstall, later)
      return () => {
        promptActive = false
      }
    },
    [status, install, requestInstall, showFailure]
  )

  return null
}
