import { toastIcons } from '@/components/ui/toast-icons'
import type { DesktopBackupStage, DesktopBackupStatus } from '@/types/vestry-desktop'
import { useEffect } from 'react'
import { toast } from 'sonner'

const STAGE_LABELS: Record<DesktopBackupStage, string> = {
  'choosing-file': 'Choose a backup file or location',
  verifying: 'Verifying backup',
  confirming: 'Waiting for restore confirmation',
  snapshot: 'Creating backup',
  encrypting: 'Encrypting backup',
  stopping: 'Preparing local data for restore',
  'safety-snapshot': 'Creating safety snapshot',
  'restoring-databases': 'Restoring databases',
  'restoring-files': 'Restoring uploads and settings',
  'rolling-back': 'Restoring safety snapshot after an error',
  restarting: 'Restarting Vestry services',
  reloading: 'Refreshing Vestry',
}

function notify(status: Exclude<DesktopBackupStatus, { phase: 'idle' }>) {
  const id = `desktop-backup-${status.operationId}`
  switch (status.phase) {
    case 'running':
      toast.loading(status.mode === 'export' ? 'Exporting backup' : 'Restoring backup', {
        id,
        description: [STAGE_LABELS[status.stage], status.filename].filter(Boolean).join(' · '),
        duration: Number.POSITIVE_INFINITY,
        dismissible: false,
      })
      break
    case 'completed':
      toast.success(status.mode === 'export' ? 'Encrypted backup exported' : 'Backup restored', {
        id,
        icon: status.mode === 'export' ? toastIcons.download : toastIcons.restore,
        description: status.filename,
        duration: 3_000,
        dismissible: true,
      })
      break
    case 'failed':
      toast.error(status.mode === 'export' ? 'Could not export backup' : 'Could not restore backup', {
        id,
        description: status.error,
        duration: 8_000,
        dismissible: true,
      })
      break
    case 'cancelled':
      toast.dismiss(id)
      break
  }
}

export function DesktopBackupNotifications() {
  const desktop = window.vestryDesktop
  useEffect(() => {
    if (!desktop?.onBackupStatus || !desktop.getBackupStatus) return
    let active = true
    let sequence = -1
    let loadingId: string | undefined
    const apply = (status: DesktopBackupStatus) => {
      if (!active || status.sequence <= sequence) return
      sequence = status.sequence
      if (status.phase === 'idle') return
      loadingId = status.phase === 'running' ? `desktop-backup-${status.operationId}` : undefined
      notify(status)
      if (status.phase !== 'running') {
        void desktop.acknowledgeBackupStatus(status.operationId).catch(() => undefined)
      }
    }
    // Subscribe first so a late snapshot cannot overwrite a newer live event.
    const unsubscribe = desktop.onBackupStatus(apply)
    void desktop
      .getBackupStatus()
      .then(apply)
      .catch(() => undefined)
    return () => {
      active = false
      unsubscribe()
      if (loadingId) toast.dismiss(loadingId)
    }
  }, [desktop])
  return null
}
