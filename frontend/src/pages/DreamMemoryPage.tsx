import { SETTINGS_PAGES } from '@/components/layout/settingsNavigation'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { DreamMarkdownEditor } from '@/components/memory/DreamMarkdownEditor'
import { Button } from '@/components/ui/Button'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { Skeleton } from '@/components/ui/skeleton'
import { useUserAuth } from '@/contexts/UserAuthContext'
import {
  type DreamProfileResponse,
  useDreamProfile,
  useDreamProfileComparison,
  useDreamProfileStatus,
  useDreamProfileWrite,
  useMarkDreamProfileSeen,
} from '@/hooks/useDreamProfile'
import { UserApiError } from '@/lib/userClient'
import { cn } from '@/lib/utils'
import { formatDistanceToNow, parseISO } from 'date-fns'
import { BookPlus } from '@/components/icons/AppIcons'
import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router'
import { toast } from 'sonner'

const DEFAULT_PROFILE_TITLE = 'Dream financial profile'
// This is an initial editing scaffold only. Persisted Dream documents remain free-form Markdown.
const DEFAULT_PROFILE_MARKDOWN = [
  '## Cashflow profile',
  '',
  '## Spending pattern',
  '',
  '## Risk and constraints',
  '',
  '## Goals and upcoming events',
  '',
  '## Evidence boundary',
].join('\n')
const DreamProfileDiffView = lazy(() =>
  import('@/components/memory/DreamProfileDiffView').then((module) => ({
    default: module.DreamProfileDiffView,
  }))
)

interface DreamComparisonTarget {
  headRevisionId: string
  baseRevisionId: string | null
}

function parseDate(value?: string | null): Date | null {
  if (!value) return null
  const parsed = parseISO(value)
  return Number.isNaN(parsed.getTime()) ? null : parsed
}

function relativeTime(value?: string | null): string {
  const parsed = parseDate(value)
  if (!parsed) return 'Never'
  return formatDistanceToNow(parsed, { addSuffix: true })
}

interface ProfileBaseline {
  revisionId: string | null
  title: string
  body: string
}

function normalizeDreamProfileText(text: string): string {
  return text.replace(/\r\n/g, '\n').trim()
}

function profileBaselineFromValues({
  exists,
  revisionId,
  title,
  persistedBody,
}: {
  exists?: boolean
  revisionId?: string | null
  title?: string | null
  persistedBody?: string | null
}): ProfileBaseline {
  const profileBody = persistedBody || ''
  const body =
    exists === false && normalizeDreamProfileText(profileBody).length === 0
      ? DEFAULT_PROFILE_MARKDOWN
      : profileBody

  return {
    revisionId: revisionId ?? null,
    title: title || DEFAULT_PROFILE_TITLE,
    body,
  }
}

function profileBaselineFromDream(profile: DreamProfileResponse | null): ProfileBaseline {
  return profileBaselineFromValues({
    exists: profile?.exists,
    revisionId: profile?.current_revision_id,
    title: profile?.title,
    persistedBody: profile?.content_markdown,
  })
}

function ProfileEditor({
  profile,
  isLoading,
  error,
}: {
  profile: DreamProfileResponse | null
  isLoading: boolean
  error: unknown
}) {
  const writeProfile = useDreamProfileWrite()
  const [title, setTitle] = useState(DEFAULT_PROFILE_TITLE)
  const [body, setBody] = useState('')
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle')
  const [savedProfile, setSavedProfile] = useState<ProfileBaseline>(() =>
    profileBaselineFromDream(profile)
  )
  const lastAutosavedDraftRef = useRef<string | null>(null)
  const lastSavedProfileRef = useRef<ProfileBaseline | null>(null)
  const profileExists = profile?.exists
  const profileRevisionId = profile?.current_revision_id
  const profileTitle = profile?.title
  const profileBody = profile?.content_markdown
  useEffect(() => {
    const incoming = profileBaselineFromValues({
      exists: profileExists,
      revisionId: profileRevisionId,
      title: profileTitle,
      persistedBody: profileBody,
    })
    const lastSaved = lastSavedProfileRef.current
    const isAutosaveEcho =
      lastSaved !== null &&
      incoming.title.trim() === lastSaved.title.trim() &&
      normalizeDreamProfileText(incoming.body) === normalizeDreamProfileText(lastSaved.body)

    setSavedProfile(incoming)

    if (isAutosaveEcho) return

    setTitle(incoming.title)
    setBody(incoming.body)
    setSaveState('idle')
    lastAutosavedDraftRef.current = null
    lastSavedProfileRef.current = incoming
  }, [profileBody, profileExists, profileRevisionId, profileTitle])

  const cleanTitle = title.trim()
  const cleanBody = normalizeDreamProfileText(body)
  const savedTitle = savedProfile.title.trim()
  const savedBody = normalizeDreamProfileText(savedProfile.body)
  const dirty = cleanTitle !== savedTitle || cleanBody !== savedBody
  const canSave = cleanTitle.length > 0 && dirty
  const saving = writeProfile.isPending

  const save = useCallback(async () => {
    if (!canSave || saving) return
    const draftKey = `${savedProfile.revisionId ?? 'new'}:${cleanTitle}\n${cleanBody}`
    if (lastAutosavedDraftRef.current === draftKey) return
    try {
      setSaveState('saving')
      const response = await writeProfile.mutateAsync({
        base_revision_id: savedProfile.revisionId,
        title: cleanTitle,
        content_markdown: cleanBody,
      })
      const nextSaved = profileBaselineFromDream(response)
      setSavedProfile(nextSaved)
      lastSavedProfileRef.current = nextSaved
      lastAutosavedDraftRef.current = draftKey
      setSaveState('saved')
    } catch (err) {
      const message = err instanceof UserApiError ? err.message : 'Failed to save Dream profile.'
      setSaveState('error')
      toast.error('Profile save failed', { description: message })
    }
  }, [canSave, cleanBody, cleanTitle, savedProfile.revisionId, saving, writeProfile])

  useEffect(() => {
    if (!dirty) {
      if (saveState !== 'idle') setSaveState('idle')
      return undefined
    }
    if (!canSave || saving) return undefined
    const timer = window.setTimeout(() => {
      void save()
    }, 1700)
    return () => window.clearTimeout(timer)
  }, [canSave, dirty, save, saveState, saving])

  if (isLoading) {
    return (
      <section className="mx-auto w-full max-w-3xl animate-pulse space-y-5 py-12">
        <div className="h-8 w-56 rounded bg-muted" />
        <div className="h-72 rounded bg-surface-soft" />
      </section>
    )
  }

  if (error) {
    const message = error instanceof UserApiError ? error.message : 'Failed to load Dream profile.'
    return (
      <section className="mx-auto w-full max-w-3xl py-12 text-sm text-red-ink">{message}</section>
    )
  }

  return (
    <section
      className="mx-auto flex w-full max-w-3xl flex-col gap-5 py-10"
      data-testid="dream-profile-editor"
    >
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <label htmlFor="dream-profile-title" className="sr-only">
            Dream profile title
          </label>
          <input
            id="dream-profile-title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            className="vestry-type-display w-full border-0 bg-transparent p-0 text-foreground outline-none placeholder:text-disabled"
            placeholder={DEFAULT_PROFILE_TITLE}
            data-testid="dream-profile-title"
          />
          {saveState === 'saving' ? (
            <div className="vestry-type-small mt-3 text-muted-foreground">Saving...</div>
          ) : saveState === 'saved' ? (
            <div className="vestry-type-small mt-3 text-muted-foreground">Saved</div>
          ) : saveState === 'error' ? (
            <div className="vestry-type-small mt-3 text-red-ink">Autosave failed</div>
          ) : profile?.updated_at ? (
            <div className="vestry-type-small mt-3 text-muted-foreground">
              Updated {relativeTime(profile.updated_at)}
            </div>
          ) : null}
        </div>
        <div className="vestry-type-small shrink-0 text-right text-subtle">
          {saveState === 'saving' ? 'Saving...' : saveState === 'error' ? 'Not saved' : null}
        </div>
      </div>

      <DreamMarkdownEditor markdown={body} onMarkdownChange={setBody} />
    </section>
  )
}

function ChangesLoadingState() {
  return (
    <section className="flex h-full w-full flex-col gap-4 p-5">
      <div className="space-y-2">
        <Skeleton className="h-5 w-36" />
        <Skeleton className="h-3 w-48" />
      </div>
      <Skeleton className="min-h-0 flex-1 rounded-xl" />
    </section>
  )
}

function ChangesMessage({ children }: { children: string }) {
  return (
    <section className="flex h-full w-full items-center p-5">
      <VestryCard className="flex min-h-72 w-full items-center justify-center">
        <VestryStatusPill>{children}</VestryStatusPill>
      </VestryCard>
    </section>
  )
}

export function DreamMemoryPage() {
  const { me } = useUserAuth()
  const userId = me?.id ?? null
  const dreamEnabled = me?.capabilities.dreamProfile === true
  const [searchParams, setSearchParams] = useSearchParams()
  const changesOpen = searchParams.get('view') === 'changes'
  const dreamProfile = useDreamProfile(userId, {
    enabled: Boolean(userId && dreamEnabled),
  })
  const dreamStatus = useDreamProfileStatus(userId, {
    enabled: Boolean(userId && dreamEnabled),
  })
  const profile = dreamProfile.data ?? null
  const headRevisionId =
    dreamStatus.data?.current_revision_id ?? profile?.current_revision_id ?? null
  const [comparisonTarget, setComparisonTarget] = useState<DreamComparisonTarget | null>(null)

  useEffect(() => {
    if (!changesOpen || !headRevisionId || !dreamStatus.isSuccess) return
    setComparisonTarget((current) => {
      if (current?.headRevisionId === headRevisionId) return current
      const baseRevisionId =
        dreamStatus.data.has_unseen_changes &&
        dreamStatus.data.last_seen_revision_id !== headRevisionId
          ? (dreamStatus.data.last_seen_revision_id ?? null)
          : null
      return { headRevisionId, baseRevisionId }
    })
  }, [
    changesOpen,
    dreamStatus.data?.has_unseen_changes,
    dreamStatus.data?.last_seen_revision_id,
    dreamStatus.isSuccess,
    headRevisionId,
  ])

  const comparison = useDreamProfileComparison(
    userId,
    {
      headRevisionId: comparisonTarget?.headRevisionId ?? null,
      baseRevisionId: comparisonTarget?.baseRevisionId ?? null,
    },
    { enabled: dreamEnabled && changesOpen && comparisonTarget !== null }
  )
  const { mutateAsync: markProfileSeen } = useMarkDreamProfileSeen(userId)
  const acknowledgedRevisionRef = useRef<string | null>(null)

  const acknowledgeComparison = useCallback(
    (revisionId: string) => {
      if (
        !changesOpen ||
        !dreamStatus.data?.has_unseen_changes ||
        revisionId !== comparisonTarget?.headRevisionId ||
        acknowledgedRevisionRef.current === revisionId
      ) {
        return
      }
      acknowledgedRevisionRef.current = revisionId
      // One rendered revision gets one automatic acknowledgement attempt per
      // page mount. The mutation rolls back optimistic state on failure; do not
      // turn a persistent API error into an effect-driven request loop.
      void markProfileSeen({ through_revision_id: revisionId }).catch(() => undefined)
    },
    [
      changesOpen,
      comparisonTarget?.headRevisionId,
      dreamStatus.data?.has_unseen_changes,
      markProfileSeen,
    ]
  )

  const setChangesOpen = useCallback(
    (open: boolean) => {
      const next = new URLSearchParams(searchParams)
      if (open) next.set('view', 'changes')
      else next.delete('view')
      setSearchParams(next, { replace: true })
    },
    [searchParams, setSearchParams]
  )

  const changesContent = (() => {
    if (!dreamEnabled) {
      return <ChangesMessage>Dream profile is unavailable in this installation.</ChangesMessage>
    }
    if (!userId) return <ChangesMessage>Sign in to view Dream profile changes.</ChangesMessage>
    if (
      dreamProfile.isLoading ||
      dreamStatus.isLoading ||
      (headRevisionId && (!comparisonTarget || comparison.isLoading))
    ) {
      return <ChangesLoadingState />
    }
    if (dreamProfile.error || dreamStatus.error || comparison.error) {
      const error = dreamProfile.error ?? dreamStatus.error ?? comparison.error
      const message =
        error instanceof UserApiError ? error.message : 'Failed to load Dream profile changes.'
      return <ChangesMessage>{message}</ChangesMessage>
    }
    if (!headRevisionId || !profile?.exists) {
      return <ChangesMessage>Your Dream profile does not have any revisions yet.</ChangesMessage>
    }
    if (!comparison.data) {
      return <ChangesMessage>No Dream profile comparison is available.</ChangesMessage>
    }
    return (
      <Suspense fallback={<ChangesLoadingState />}>
        <DreamProfileDiffView
          comparison={comparison.data}
          isRefreshing={dreamProfile.isFetching || dreamStatus.isFetching || comparison.isFetching}
          onClose={() => setChangesOpen(false)}
          onPresented={acknowledgeComparison}
          onRefresh={() => {
            void Promise.all([dreamProfile.refetch(), dreamStatus.refetch(), comparison.refetch()])
          }}
        />
      </Suspense>
    )
  })()

  if (!dreamEnabled) {
    return (
      <div className="flex h-full w-full flex-col overflow-hidden bg-background">
        <AccountsWorkspaceHeader
          breadcrumbs={[{ label: SETTINGS_PAGES.memory.text, to: SETTINGS_PAGES.memory.href }, { label: SETTINGS_PAGES.dream.text }]}
        />
        <main className="min-h-0 min-w-0 flex-1">
          <ChangesMessage>Dream profile is unavailable in this installation.</ChangesMessage>
        </main>
      </div>
    )
  }

  return (
    <div className="relative flex h-full w-full flex-col overflow-hidden bg-background xl:flex-row">
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <AccountsWorkspaceHeader
          breadcrumbs={[{ label: SETTINGS_PAGES.memory.text, to: SETTINGS_PAGES.memory.href }, { label: SETTINGS_PAGES.dream.text }]}
          actions={
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={() => setChangesOpen(true)}
              disabled={changesOpen}
              aria-hidden={changesOpen}
              aria-label="View Dream profile changes"
              title="Profile changes"
              className={cn(
                'relative text-muted-foreground transition-opacity duration-100 hover:text-foreground motion-reduce:transition-none',
                changesOpen
                  ? 'pointer-events-none opacity-0'
                  : 'opacity-100 delay-300 motion-reduce:delay-0'
              )}
              data-testid="dream-changes-toggle"
            >
              <BookPlus className="size-4" strokeWidth={1.8} aria-hidden />
              {dreamStatus.data?.has_unseen_changes ? (
                <span
                  className="absolute right-0.5 top-0.5 size-1.5 rounded-full bg-blue-500 ring-2 ring-white"
                  aria-hidden
                  data-testid="dream-changes-unread"
                />
              ) : null}
            </Button>
          }
        />
        <main className="min-h-0 min-w-0 flex-1 overflow-y-auto px-6">
          {!userId ? (
            <section className="mx-auto max-w-3xl py-12 text-sm text-muted-foreground">
              Sign in to view your Dream profile.
            </section>
          ) : (
            <ProfileEditor
              profile={profile}
              isLoading={dreamProfile.isLoading}
              error={dreamProfile.error}
            />
          )}
        </main>
      </div>
      <aside
        aria-label="Dream profile changes"
        aria-hidden={!changesOpen}
        inert={!changesOpen ? true : undefined}
        className={cn(
          'relative flex min-h-0 flex-col overflow-hidden border-border/80 border-t xl:shrink-0 xl:border-t-0 xl:border-l',
          'transition-[width,min-height,max-height,flex-grow,flex-basis,border-color] duration-300 ease-in-out motion-reduce:transition-none',
          changesOpen
            ? 'min-h-[320px] flex-[1.2_1_0%] xl:w-[clamp(560px,55%,900px)] xl:min-h-0 xl:flex-none'
            : 'pointer-events-none min-h-0 max-h-0 flex-none border-transparent xl:max-h-none xl:w-0'
        )}
        data-testid="dream-changes-panel"
      >
        <div className="flex min-h-0 w-full min-w-full flex-1 flex-col xl:min-w-[560px]">
          {changesOpen ? changesContent : null}
        </div>
      </aside>
    </div>
  )
}
