import { ModelPickerPowerSlider } from '@/components/codex/model-picker/ModelPickerPowerSlider'
import '@/components/codex/model-picker/codex-power-slider-theme.css'
import { GROUPED_FORM_SURFACE_CLASS } from '@/components/ui/grouped-form-surface'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { ChatModelEffortPicker } from '@/pages/ChatPage/ChatModelEffortPicker'
import {
  CHAT_MODEL_PROVIDERS,
  chatModelIdForEffort,
  chatModelReasoningEffort,
  chatReasoningEffortLabel,
  effortOptionsForProvider,
  providerForChatModel,
} from '@/pages/ChatPage/chatModelSelection'
import {
  type ChatModelPreferences,
  useChatModelPreferences,
} from '@/pages/ChatPage/useChatModelPreferences'
import { toast } from 'sonner'
import { SettingsRow } from './SettingsPage'
import { SettingsRowTitle } from './SettingsRowTitle'
import { SettingsSectionTitle } from './SettingsSectionTitle'

export function ChatModelSettings() {
  const { me } = useUserAuth()
  const { preferences, updatePreferences } = useChatModelPreferences(me?.id)
  const defaultModel = providerForChatModel(preferences.defaultModeId)
  const effort = chatModelReasoningEffort(preferences.defaultModeId)
  const efforts = effortOptionsForProvider(defaultModel)
  const canEdit = Boolean(me?.id)
  const save = (
    patch:
      | Partial<ChatModelPreferences>
      | ((current: ChatModelPreferences) => Partial<ChatModelPreferences>)
  ) => {
    try {
      updatePreferences(patch)
    } catch {
      toast.error('Could not save model preferences', {
        description: 'Allow local storage and try again.',
      })
    }
  }

  return (
    <>
      <p className="-mt-5 text-sm text-muted-foreground">
        Choose the default model for new chats and how hard it thinks.
      </p>
      <section className="space-y-3" aria-labelledby="chat-model-defaults-title">
        <SettingsSectionTitle id="chat-model-defaults-title">Defaults</SettingsSectionTitle>
        <div className={GROUPED_FORM_SURFACE_CLASS}>
          <SettingsRow>
            <SettingsRowTitle as="h3">Default model</SettingsRowTitle>
            <ChatModelEffortPicker
              model={preferences.defaultModeId}
              providers={CHAT_MODEL_PROVIDERS}
              onModelChange={(defaultModeId) => save({ defaultModeId })}
              ariaLabel="Default model"
              disabled={!canEdit}
            />
          </SettingsRow>
          <div className="mx-4 border-t border-foreground/[0.06]" />
          <SettingsRow className="sm:grid-cols-[minmax(0,1fr)_minmax(220px,38%)]">
            <SettingsRowTitle
              as="h3"
              description="How long the model thinks before it answers. You can change it per chat."
            >
              Default effort
            </SettingsRowTitle>
            <div className="codex-power-slider-theme min-w-0 space-y-2">
              <div className="grid grid-cols-3 items-center gap-2 px-2 text-xs text-muted-foreground">
                <span>Faster</span>
                <span className="text-center text-sm font-medium text-foreground">
                  {chatReasoningEffortLabel(effort)}
                </span>
                <span className="text-right">More thorough</span>
              </div>
              <ModelPickerPowerSlider
                selectedIndex={Math.max(0, efforts.indexOf(effort))}
                optionCount={efforts.length}
                onSelect={(index) =>
                  save({
                    defaultModeId: chatModelIdForEffort(defaultModel, efforts[index]),
                  })
                }
                ariaLabel="Default effort"
                valueText={chatReasoningEffortLabel(effort)}
                disabled={!canEdit || efforts.length < 2}
              />
            </div>
          </SettingsRow>
        </div>
      </section>

    </>
  )
}
