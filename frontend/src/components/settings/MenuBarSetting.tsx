import { SETTINGS_FIELDS } from '@/components/layout/settingsNavigation'
import { SettingsRow } from '@/components/settings/SettingsPage'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { Switch } from '@/components/ui/switch'
import { toastIcons } from '@/components/ui/toast-icons'
import type { DesktopMenuBarPreferences } from '@/types/vestry-desktop'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'

export function MenuBarSetting() {
  const desktopApi = window.vestryDesktop
  const [preferences, setPreferences] = useState<DesktopMenuBarPreferences | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!desktopApi) return

    let active = true
    void desktopApi
      .getMenuBarPreferences()
      .then((nextPreferences) => {
        if (active) setPreferences(nextPreferences)
      })
      .catch((error: unknown) => {
        if (!active) return
        toast.error('Could not load desktop preferences', {
          description: error instanceof Error ? error.message : String(error),
        })
      })

    return () => {
      active = false
    }
  }, [desktopApi])

  async function setMenuBarEnabled(enabled: boolean) {
    if (!desktopApi || !preferences?.supported) return

    setSaving(true)
    try {
      const nextPreferences = await desktopApi.setMenuBarPreferences({ enabled })
      setPreferences(nextPreferences)
      toast.success(enabled ? 'Vestry added to the menu bar' : 'Vestry removed from the menu bar', {
        icon: enabled ? toastIcons.add : toastIcons.delete,
      })
    } catch (error) {
      toast.error('Could not update the menu bar', {
        description: error instanceof Error ? error.message : String(error),
      })
    } finally {
      setSaving(false)
    }
  }

  const supported = preferences?.supported ?? false

  return (
    <SettingsRow id={SETTINGS_FIELDS.menuBar.id}>
      <SettingsRowTitle description="Open Vestry and start a chat from the menu bar.">
        {SETTINGS_FIELDS.menuBar.text}
      </SettingsRowTitle>
      <Switch
        checked={preferences?.enabled ?? false}
        disabled={!desktopApi || !supported || saving || preferences === null}
        onCheckedChange={(enabled) => void setMenuBarEnabled(enabled)}
        aria-label={SETTINGS_FIELDS.menuBar.text}
      />
      {preferences && !supported && (
        <p className="text-sm text-muted-foreground sm:col-span-2">Available on macOS.</p>
      )}
    </SettingsRow>
  )
}
