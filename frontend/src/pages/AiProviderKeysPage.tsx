import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import {
  DESKTOP_API_KEYS_FORM_ID,
  DesktopApiKeysCard,
  type DesktopApiKeysSaveState,
} from '@/components/desktop/DesktopApiKeysCard'
import { Button } from '@/components/ui/Button'
import { Key01Icon } from '@hugeicons/core-free-icons'
import { useState } from 'react'

const INITIAL_SAVE_STATE: DesktopApiKeysSaveState = { hasChanges: false, isSaving: false }

export function AiProviderKeysPage() {
  const [saveState, setSaveState] = useState<DesktopApiKeysSaveState>(INITIAL_SAVE_STATE)

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'API Keys', icon: Key01Icon }]} />

      <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-10 pt-10 lg:px-16 lg:pt-12">
        <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
          <header className="mb-2">
            <h1 className="text-2xl font-medium tracking-[-0.03em]">AI provider keys</h1>
            <p className="mt-2 text-sm leading-6 text-zinc-500">
              Manage encrypted provider credentials for your Vestry account. Keys are never returned
              to the browser after saving.
            </p>
          </header>

          <DesktopApiKeysCard onSaveStateChange={setSaveState} />
        </div>
      </main>

      <footer className="shrink-0 border-t border-zinc-200 bg-white px-8 py-3 lg:px-16">
        <div className="mx-auto flex w-full max-w-4xl items-center justify-end">
          <Button
            type="submit"
            size="sm"
            form={DESKTOP_API_KEYS_FORM_ID}
            disabled={!saveState.hasChanges || saveState.isSaving}
          >
            {saveState.isSaving ? 'Saving...' : 'Save changes'}
          </Button>
        </div>
      </footer>
    </div>
  )
}
