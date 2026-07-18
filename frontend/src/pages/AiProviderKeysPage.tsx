import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import {
  DESKTOP_API_KEYS_FORM_ID,
  DesktopApiKeysCard,
  type DesktopApiKeysSaveState,
  isDesktopApp,
} from '@/components/desktop/DesktopApiKeysCard'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { Button } from '@/components/ui/Button'
import { AiSettingIcon } from '@hugeicons/core-free-icons'
import { useState } from 'react'

const INITIAL_SAVE_STATE: DesktopApiKeysSaveState = { hasChanges: false, isSaving: false }

export function AiProviderKeysPage() {
  const desktopApp = isDesktopApp()
  const [saveState, setSaveState] = useState<DesktopApiKeysSaveState>(INITIAL_SAVE_STATE)

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'AI providers', icon: AiSettingIcon }]} />

      <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-10 pt-10 lg:px-16 lg:pt-12">
        <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
          <header className="mb-2">
            <h1 className="text-2xl font-medium tracking-[-0.03em]">AI provider keys</h1>
            <p className="mt-2 max-w-xl text-sm leading-6 text-zinc-500">
              Manage the model providers used by Vestry's local services on this Mac.
            </p>
          </header>

          {desktopApp ? (
            <DesktopApiKeysCard onSaveStateChange={setSaveState} />
          ) : (
            <div className="rounded-[18px] border border-zinc-200 bg-white p-6">
              <SettingsRowTitle>Available in the desktop app</SettingsRowTitle>
              <p className="mt-2 text-sm leading-6 text-zinc-600">
                Provider keys are stored in the macOS Keychain and can only be managed from the
                Vestry desktop app.
              </p>
            </div>
          )}
        </div>
      </main>

      {desktopApp ? (
        <footer className="shrink-0 border-t border-zinc-200 bg-white px-8 py-3 lg:px-16">
          <div className="mx-auto flex w-full max-w-4xl items-center justify-end">
            <Button
              type="submit"
              form={DESKTOP_API_KEYS_FORM_ID}
              disabled={!saveState.hasChanges || saveState.isSaving}
            >
              {saveState.isSaving ? 'Saving...' : 'Save changes'}
            </Button>
          </div>
        </footer>
      ) : null}
    </div>
  )
}
