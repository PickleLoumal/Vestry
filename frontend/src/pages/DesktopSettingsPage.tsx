import { ComputerIcon } from '@/components/common/computerIcon'
import { toastIcons } from '@/components/ui/toast-icons'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { GROUPED_FORM_SURFACE_CLASS } from '@/components/ui/grouped-form-surface'
import { Switch } from '@/components/ui/switch'
import type { DesktopMenuBarPreferences } from '@/types/vestry-desktop'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'

export function DesktopSettingsPage() {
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
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Desktop app', icon: ComputerIcon }]} />

      <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-10 pt-10 lg:px-16 lg:pt-12">
        <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
          <header className="mb-2">
            <h1 className="text-2xl font-medium tracking-[-0.03em]">Desktop app</h1>
          </header>

          <section className={GROUPED_FORM_SURFACE_CLASS}>
            <div className="grid min-h-16 gap-4 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-8">
              <div>
                <SettingsRowTitle description="Adds Vestry to the macOS menu bar using a native system menu.">
                  Show in menu bar
                </SettingsRowTitle>
                <p className="mt-1 text-sm leading-5 text-muted-foreground">
                  Open Vestry, start a new chat, or jump to key financial views from the menu bar.
                </p>
              </div>
              <Switch
                checked={preferences?.enabled ?? false}
                disabled={!desktopApi || !supported || saving || preferences === null}
                onCheckedChange={(enabled) => void setMenuBarEnabled(enabled)}
                aria-label="Show in menu bar"
                className="focus-visible:ring-0 focus-visible:ring-offset-0"
              />
            </div>

            {preferences && !supported ? (
              <p className="border-t border-foreground/[0.06] px-4 py-3 text-sm text-muted-foreground">
                The native menu bar integration is available on macOS.
              </p>
            ) : null}
          </section>
        </div>
      </main>
    </div>
  )
}
