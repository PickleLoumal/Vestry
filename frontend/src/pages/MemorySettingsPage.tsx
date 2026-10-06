import { toastIcons } from '@/components/ui/toast-icons'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { Button } from '@/components/ui/Button'
import {
  GROUPED_FORM_DIVIDER_CLASS,
  GROUPED_FORM_SURFACE_CLASS,
} from '@/components/ui/grouped-form-surface'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useMemoryEdit, useMemoryWiki } from '@/hooks/useMemoryFiles'
import type { WikiOrganization } from '@/shared/api/generated/model'
import { Book03Icon, Loading03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'

const stageLabels = {
  queued: 'Waiting',
  preparing: 'Preparing',
  organizing: 'Organizing',
  reviewing: 'Reviewing sources',
  publishing: 'Publishing',
  completed: 'Completed',
  failed: 'Failed',
  cancelled: 'Stopped',
}

export function MemorySettingsPage() {
  const { me } = useUserAuth()
  const wiki = useMemoryWiki(me?.id ?? null)
  const edit = useMemoryEdit(me?.id ?? null)
  const preferences = wiki.data
  const status = preferences?.state
  const organization = preferences?.organization
  const [organizationId, setOrganizationId] = useState<string | null>(null)
  const organizing = (edit.isPending && Boolean(edit.variables?.rebuild)) || status === 'updating'
  const progress = edit.isPending && edit.variables?.rebuild ? 0 : (organization?.progress ?? 0)
  const stage =
    edit.isPending && edit.variables?.rebuild ? 'queued' : (organization?.stage ?? 'queued')

  useEffect(() => {
    if (!organization || organization.id !== organizationId) return
    if (organization.stage === 'completed') {
      setOrganizationId(null)
      toast.success('Memory organized', { icon: toastIcons.organize })
    } else if (organization.stage === 'failed' || organization.stage === 'cancelled') {
      setOrganizationId(null)
      toast.error(
        organization.stage === 'failed'
          ? 'Could not organize memory'
          : 'Memory organization stopped'
      )
    }
  }, [organization, organizationId])

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Memory', icon: Book03Icon }]} />
      <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-10 pt-10 lg:px-16 lg:pt-12">
        <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
          <header className="mb-2">
            <h1 className="text-2xl font-medium tracking-[-0.03em]">Memory</h1>
            <p className="mt-2 text-sm text-zinc-500">
              Choose how Vestry learns and uses your memory.
            </p>
          </header>
          {wiki.isPending ? (
            <Skeleton className="h-48 w-full rounded-xl" />
          ) : wiki.error ? (
            <div role="alert" className="rounded-xl border p-6">
              Could not load your memory settings.{' '}
              <Button variant="ghost" onClick={() => void wiki.refetch()}>
                Retry
              </Button>
            </div>
          ) : (
            preferences && (
              <>
                <section className={`${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS}`}>
                  <div className="grid min-h-16 gap-4 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-8">
                    <div>
                      <SettingsRowTitle>Learn from conversations</SettingsRowTitle>
                      <p className="mt-1 text-sm leading-5 text-zinc-500">
                        Remember useful details from new conversations.
                      </p>
                    </div>
                    <Switch
                      aria-label="Learn from conversations"
                      checked={preferences.learn_from_conversations}
                      disabled={edit.isPending}
                      onCheckedChange={(checked) =>
                        edit.mutate({
                          preferences: {
                            learn_from_conversations: checked,
                            use_in_answers: preferences.use_in_answers,
                          },
                        })
                      }
                      className="focus-visible:ring-0 focus-visible:ring-offset-0"
                    />
                  </div>
                  <div className="grid min-h-16 gap-4 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-8">
                    <div>
                      <SettingsRowTitle>Use memory in answers</SettingsRowTitle>
                      <p className="mt-1 text-sm leading-5 text-zinc-500">
                        Refer to saved topics when answering your questions.
                      </p>
                    </div>
                    <Switch
                      aria-label="Use memory in answers"
                      checked={preferences.use_in_answers}
                      disabled={edit.isPending}
                      onCheckedChange={(checked) =>
                        edit.mutate({
                          preferences: {
                            learn_from_conversations: preferences.learn_from_conversations,
                            use_in_answers: checked,
                          },
                        })
                      }
                      className="focus-visible:ring-0 focus-visible:ring-offset-0"
                    />
                  </div>
                </section>
                <section className={GROUPED_FORM_SURFACE_CLASS}>
                  <div className="grid min-h-16 gap-4 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-8">
                    <div>
                      <SettingsRowTitle>Organize memory</SettingsRowTitle>
                      <p className="mt-1 text-sm leading-5 text-zinc-500">
                        {status === 'updating'
                          ? 'Organizing your knowledge…'
                          : status === 'migration_needed'
                            ? 'Your conversation history is ready to be organized into connected topics.'
                            : status === 'failed'
                              ? 'The latest update could not finish. Your saved knowledge is still available.'
                              : 'Update connected topics using your conversation history.'}
                      </p>
                    </div>
                    <Button
                      variant="outline"
                      size="sm"
                      className="relative min-w-40 overflow-hidden"
                      disabled={edit.isPending || organizing}
                      aria-busy={organizing}
                      onClick={() =>
                        edit.mutate(
                          { rebuild: true },
                          {
                            onSuccess: (result) => {
                              setOrganizationId((result as WikiOrganization).id)
                              if (!navigator.onLine) {
                                toast.info('Memory organization queued', {
                                  icon: toastIcons.queue,
                                  description: 'It will continue when Vestry is open and online.',
                                })
                              }
                            },
                            onError: () => toast.error('Could not start memory organization'),
                          }
                        )
                      }
                    >
                      {organizing ? (
                        <>
                          <span
                            aria-hidden
                            className="absolute inset-y-0 left-0 bg-zinc-100 transition-[width]"
                            style={{ width: `${progress}%` }}
                          />
                          <span
                            role="progressbar"
                            aria-label="Memory organization"
                            aria-valuemin={0}
                            aria-valuemax={100}
                            aria-valuenow={progress}
                            aria-valuetext={`${stageLabels[stage]}, ${progress}% of steps completed`}
                            className="relative inline-flex items-center gap-1.5"
                          >
                            <HugeiconsIcon
                              icon={Loading03Icon}
                              size={14}
                              strokeWidth={1.6}
                              className="animate-spin"
                              aria-hidden
                            />
                            {stageLabels[stage]}… {progress}%
                          </span>
                        </>
                      ) : (
                        'Organize memory'
                      )}
                    </Button>
                  </div>
                </section>
              </>
            )
          )}
          {edit.error && (
            <p role="alert" className="text-sm text-destructive">
              {edit.error.message}
            </p>
          )}
        </div>
      </main>
    </div>
  )
}
