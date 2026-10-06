import { UniverSheetsCorePreset } from '@univerjs/preset-sheets-core'
import { INotificationService, UniverUIPlugin } from '@univerjs/ui'
import { toast } from 'sonner'
import { toastStatusIcons } from '@/components/ui/toast-icons'

// Univer's default service mounts an unscoped Sonner host, duplicating app toasts.
// Route its notifications through Vestry's existing host and native queue instead.
const workbookNotifications: INotificationService = {
  show({ title, content, type = 'message', duration, icon, closable = true, position }) {
    const id = toast[type](title, {
      description: content,
      duration,
      icon: icon ?? toastStatusIcons[type === 'message' ? 'info' : type],
      closeButton: closable,
      position,
    })
    return {
      dispose: () => {
        toast.dismiss(id)
      },
    }
  },
}

/** Configure the actual UI plugin: the preset does not forward dependency overrides. */
export function workbookCorePreset(container: HTMLElement) {
  const preset = UniverSheetsCorePreset({
    container,
    header: true,
    toolbar: true,
    ribbonType: 'simple',
    customFontFamily: {
      override: false,
      list: [{ value: 'Inter Variable', label: 'Inter', category: 'sans-serif' }],
    },
    formulaBar: true,
    disableAutoFocus: true,
  })
  for (const plugin of preset.plugins) {
    if (Array.isArray(plugin) && plugin[0] === UniverUIPlugin) {
      plugin[1] = {
        ...plugin[1],
        override: [[INotificationService, { useValue: workbookNotifications }]],
      }
    }
  }
  return preset
}
