import {
  DESKTOP_API_KEYS_FORM_ID,
  DesktopApiKeysCard,
  type DesktopApiKeysSaveState,
} from '@/components/desktop/DesktopApiKeysCard'
import { SETTINGS_PAGES } from '@/components/layout/settingsNavigation'
import { SettingsPage } from '@/components/settings/SettingsPage'
import { ChatGPTConnectionCard } from '@/components/settings/ChatGPTConnectionCard'
import { Button } from '@/components/ui/Button'
import { useState } from 'react'

const INITIAL_SAVE_STATE: DesktopApiKeysSaveState = { hasChanges: false, isSaving: false }

export function AiProviderKeysPage() {
  const [saveState, setSaveState] = useState<DesktopApiKeysSaveState>(INITIAL_SAVE_STATE)

  return (
    <SettingsPage
      title={SETTINGS_PAGES.keys.text}
      footer={
        <Button
          type="submit"
          size="sm"
          form={DESKTOP_API_KEYS_FORM_ID}
          disabled={!saveState.hasChanges || saveState.isSaving}
          aria-busy={saveState.isSaving}
        >
          {saveState.isSaving ? 'Saving…' : 'Save changes'}
        </Button>
      }
    >
      <DesktopApiKeysCard onSaveStateChange={setSaveState} />
      <ChatGPTConnectionCard />
    </SettingsPage>
  )
}
