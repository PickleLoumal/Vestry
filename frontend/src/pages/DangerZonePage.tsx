import { SETTINGS_FIELDS as fields, SETTINGS_PAGES } from '@/components/layout/settingsNavigation'
import { SettingsPage, SettingsRow } from '@/components/settings/SettingsPage'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { GROUPED_FORM_SURFACE_CLASS } from '@/components/ui/grouped-form-surface'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { customFetch } from '@/shared/api'
import {
  acknowledgeOnboardingCompletion,
  clearCompletedOnboardingStorage,
} from '@/shared/userStorage'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

export function ResetDataSetting() {
  const { me } = useUserAuth()
  const client = useQueryClient()
  const [open, setOpen] = useState(false)
  const [confirmation, setConfirmation] = useState('')
  const reset = useMutation({
    mutationFn: () => customFetch('/account/reset', { method: 'POST', body: { confirmation } }),
    onSuccess: () => {
      if (me) {
        clearCompletedOnboardingStorage(me.id)
        acknowledgeOnboardingCompletion(me.id)
      }
      client.clear()
      window.location.replace('/onboarding')
    },
  })
  return (
    <section className="space-y-3">
      <SettingsSectionTitle>Danger zone</SettingsSectionTitle>
      <div className={GROUPED_FORM_SURFACE_CLASS}>
        <SettingsRow id={fields.reset.id}>
          <SettingsRowTitle description="Permanently clear your Vestry data. Your login is kept.">{fields.reset.text}</SettingsRowTitle>
          <Button variant="destructive" size="sm" onClick={() => {
            setConfirmation(''); reset.reset(); setOpen(true)
          }}>{fields.reset.text}</Button>
        </SettingsRow>
      </div>
      <AlertDialog
        open={open}
        onOpenChange={(value) => {
          if (!reset.isPending) setOpen(value)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Reset Vestry data?</AlertDialogTitle>
            <AlertDialogDescription>
              This permanently deletes your finances, chats, Memory, automations, API keys and
              preferences. You will return to setup with the same login. This cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <label htmlFor="reset-confirmation" className="text-sm">
            Type RESET to confirm
          </label>
          <Input
            id="reset-confirmation"
            value={confirmation}
            onChange={(e) => setConfirmation(e.target.value)}
            disabled={reset.isPending}
            autoComplete="off"
          />
          {reset.error && (
            <p role="alert" className="text-sm text-destructive">
              {reset.error.message}
            </p>
          )}
          <AlertDialogFooter>
            <Button variant="outline" disabled={reset.isPending} onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={confirmation !== 'RESET' || reset.isPending}
              onClick={() => reset.mutate()}
            >
              {reset.isPending ? 'Resetting…' : fields.reset.text}
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  )
}

export function DangerZonePage() {
  return <SettingsPage title={SETTINGS_PAGES.data.text}><ResetDataSetting /></SettingsPage>
}
