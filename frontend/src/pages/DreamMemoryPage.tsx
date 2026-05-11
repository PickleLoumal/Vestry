import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { Button } from '@/components/ui/Button'
import { useUserAuth } from '@/contexts/UserAuthContext'
import {
  type DreamProfilePatchItem,
  type DreamProfileResponse,
  type DreamRunSummary,
  useDreamProfile,
  useDreamProfilePatch,
  useDreamPreferencesUpdate,
  useDreamRunCreate,
  useDreamRuns,
  useDreamStatus,
} from '@/hooks/useCuratedMemory'
import { UserApiError } from '@/lib/userClient'
import { cn } from '@/lib/utils'
import { format, formatDistanceToNow, parseISO } from 'date-fns'
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ChevronDown,
  Circle,
  Clock3,
  Loader2,
  Play,
  RotateCcw,
} from 'lucide-react'
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import {
  CHAT_MODEL_PROVIDERS,
  chatModelIsThinking,
  providerForChatModel,
} from './ChatPage/chatModelSelection'

const TERMINAL_RUN_STATUSES = new Set(['applied', 'no_op', 'skipped', 'error', 'cancelled'])
const DEFAULT_PROFILE_TITLE = 'Dream financial profile'
const DEFAULT_DREAM_SECTIONS = [
  { key: 'cashflow_profile', title: 'Cashflow Profile', content: '', order: 0 },
  { key: 'spending_pattern', title: 'Spending Pattern', content: '', order: 1 },
  {
    key: 'risk_constraint_profile',
    title: 'Risk/Constraint Profile',
    content: '',
    order: 2,
  },
  {
    key: 'goals_upcoming_events',
    title: 'Goals & Upcoming Events',
    content: '',
    order: 3,
  },
  { key: 'evidence_boundary', title: 'Evidence Boundary', content: '', order: 4 },
] as const
type DreamProfileSection = NonNullable<DreamProfileResponse['sections']>[number]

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

function absoluteTime(value?: string | null): string {
  const parsed = parseDate(value)
  if (!parsed) return 'Not scheduled'
  return format(parsed, 'MMM d, h:mm a')
}

function compactInterval(seconds: number): string {
  if (seconds < 60) return `${seconds}s`
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`
  if (seconds < 86_400) return `${Math.round(seconds / 3600)}h`
  return `${Math.round(seconds / 86_400)}d`
}

function statusTone(status?: string | null): string {
  if (status === 'Running') return 'bg-blue-500'
  if (status === 'Error') return 'bg-red-500'
  if (status === 'Idle' || status === 'Loading') return 'bg-zinc-400'
  return 'bg-emerald-500'
}

function runIcon(status: string, selected: boolean) {
  const className = cn('size-3 shrink-0', selected ? 'text-zinc-900' : 'text-zinc-400')
  if (status === 'running' || status === 'queued') return <Clock3 className={className} />
  if (status === 'error' || status === 'failed') return <AlertCircle className={className} />
  if (status === 'applied' || status === 'no_op') return <CheckCircle2 className={className} />
  return <Circle className={className} />
}

function gateCopy(
  status?: string | null,
  detail?: string | null,
  sessionsSinceLast?: number,
  minSessions?: number
): string {
  if (!status) return 'Unknown'
  if (status === 'ok') return 'Eligible now'
  if (status === 'disabled') return 'Disabled'
  if (status === 'empty_inventory' || status === 'no_new_evidence') return 'No new evidence yet'
  if (status === 'too_few_sessions' || status === 'too_little_evidence') {
    const remaining =
      typeof sessionsSinceLast === 'number' && typeof minSessions === 'number'
        ? Math.max(0, minSessions - sessionsSinceLast)
        : null
    return remaining && remaining > 0
      ? `Too little evidence · ${remaining} more needed`
      : 'Too little evidence'
  }
  return detail ? `${status} · ${detail}` : status
}

function PlainTextPlaceholder() {
  return (
    <div className="pointer-events-none absolute left-0 top-0 text-[15px] leading-7 text-zinc-300">
      Start writing the Dream-maintained profile...
    </div>
  )
}

function PlainTextProfileBodyEditor({
  text,
  onTextChange,
}: {
  text: string
  onTextChange: (text: string) => void
}) {
  const editorRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (editorRef.current && editorRef.current.textContent !== text) {
      editorRef.current.textContent = text
    }
  }, [text])

  return (
    <div className="relative min-h-[520px]" data-testid="dream-profile-body-editor">
      {!text.trim() ? <PlainTextPlaceholder /> : null}
      <div
        ref={editorRef}
        className="min-h-[520px] max-w-none whitespace-pre-wrap text-[15px] leading-7 text-zinc-800 outline-none focus:outline-none focus-visible:outline-none"
        data-testid="dream-profile-body"
        contentEditable
        suppressContentEditableWarning
        spellCheck
        onInput={(event) => {
          onTextChange(event.currentTarget.textContent ?? '')
        }}
      />
    </div>
  )
}

interface ProfileBaseline {
  revisionId: string | null
  title: string
  body: string
  sections: DreamProfileSection[]
}

function renderSections(sections: DreamProfileSection[]): string {
  return [...sections]
    .sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
    .map((section) => `## ${section.title}\n${section.content ?? ''}`.trimEnd())
    .join('\n\n')
}

function normalizeDreamProfileText(text: string): string {
  return text.replace(/\r\n/g, '\n').trim()
}

function sectionsFromProfile(profile: DreamProfileResponse | null): DreamProfileSection[] {
  return profile?.sections?.length
    ? profile.sections
    : DEFAULT_DREAM_SECTIONS.map((section) => ({ ...section }))
}

function profileBaselineFromDream(profile: DreamProfileResponse | null): ProfileBaseline {
  const sections = sectionsFromProfile(profile)
  return {
    revisionId: profile?.current_revision_id ?? null,
    title: profile?.title || DEFAULT_PROFILE_TITLE,
    body: profile?.rendered_markdown || renderSections(sections),
    sections,
  }
}

function parseEditedDreamDocument(
  text: string,
  baselineSections: DreamProfileSection[]
): DreamProfilePatchItem[] {
  const normalized = normalizeDreamProfileText(text)
  if (!normalized) return []
  const sections = [...baselineSections].sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
  const headingPattern = /^##\s+(.+?)\s*$/gm
  const matches = [...normalized.matchAll(headingPattern)]
  if (matches.length === 0) {
    throw new Error('Dream profile must use the five stable section headings.')
  }
  if (normalized.slice(0, matches[0]?.index ?? 0).trim()) {
    throw new Error('Dream profile content must sit under a known section heading.')
  }
  const patches: DreamProfilePatchItem[] = []
  const seenKeys = new Set<string>()
  for (let index = 0; index < matches.length; index += 1) {
    const match = matches[index]
    const title = match[1]?.trim()
    const section = sections.find((item) => item.title === title)
    if (!section) {
      throw new Error(`Unknown Dream section heading: ${title}`)
    }
    if (seenKeys.has(section.key)) {
      throw new Error(`Duplicate Dream section heading: ${title}`)
    }
    seenKeys.add(section.key)
    const contentStart = (match.index ?? 0) + match[0].length
    const contentEnd = matches[index + 1]?.index ?? normalized.length
    const content = normalized.slice(contentStart, contentEnd).trim()
    if (content !== (section.content ?? '').trim()) {
      patches.push({
        key: section.key,
        action: content ? 'replace' : 'clear',
        content,
        reason: content ? null : 'User cleared this section.',
      })
    }
  }
  return patches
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
  const patchProfile = useDreamProfilePatch()
  const [title, setTitle] = useState(DEFAULT_PROFILE_TITLE)
  const [body, setBody] = useState('')
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle')
  const [savedProfile, setSavedProfile] = useState<ProfileBaseline>(() =>
    profileBaselineFromDream(profile)
  )
  const lastAutosavedDraftRef = useRef<string | null>(null)
  const lastSavedProfileRef = useRef<ProfileBaseline | null>(null)

  useEffect(() => {
    const incoming = profileBaselineFromDream(profile)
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
  }, [profile?.current_revision_id, profile?.rendered_markdown, profile?.title])

  const cleanTitle = title.trim()
  const cleanBody = normalizeDreamProfileText(body)
  const savedTitle = savedProfile.title.trim()
  const savedBody = normalizeDreamProfileText(savedProfile.body)
  const dirty = cleanTitle !== savedTitle || cleanBody !== savedBody
  const canSave = cleanTitle.length > 0 && dirty
  const saving = patchProfile.isPending

  const save = useCallback(async () => {
    if (!canSave || saving) return
    const draftKey = `${savedProfile.revisionId ?? 'new'}:${cleanTitle}\n${cleanBody}`
    if (lastAutosavedDraftRef.current === draftKey) return
    try {
      setSaveState('saving')
      const patches = parseEditedDreamDocument(cleanBody, savedProfile.sections)
      const response = await patchProfile.mutateAsync({
        base_revision_id: savedProfile.revisionId,
        title: cleanTitle,
        patches,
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
  }, [
    canSave,
    cleanBody,
    cleanTitle,
    patchProfile,
    savedProfile.revisionId,
    savedProfile.sections,
    saving,
  ])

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
        <div className="h-8 w-56 rounded bg-zinc-100" />
        <div className="h-72 rounded bg-zinc-50" />
      </section>
    )
  }

  if (error) {
    const message = error instanceof UserApiError ? error.message : 'Failed to load Dream profile.'
    return (
      <section className="mx-auto w-full max-w-3xl py-12 text-sm text-red-700">{message}</section>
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
            className="w-full border-0 bg-transparent p-0 text-3xl font-semibold tracking-normal text-zinc-950 outline-none placeholder:text-zinc-300"
            placeholder={DEFAULT_PROFILE_TITLE}
            data-testid="dream-profile-title"
          />
          {saveState === 'saving' ? (
            <div className="mt-3 text-xs text-zinc-500">Saving...</div>
          ) : saveState === 'saved' ? (
            <div className="mt-3 text-xs text-zinc-500">Saved</div>
          ) : saveState === 'error' ? (
            <div className="mt-3 text-xs text-red-600">Autosave failed</div>
          ) : profile?.updated_at ? (
            <div className="mt-3 text-xs text-zinc-500">
              Updated {relativeTime(profile.updated_at)}
            </div>
          ) : null}
        </div>
        <div className="w-24 shrink-0 text-right text-xs text-zinc-400">
          {saveState === 'saving' ? 'Saving...' : saveState === 'error' ? 'Not saved' : null}
        </div>
      </div>

      <PlainTextProfileBodyEditor text={body} onTextChange={setBody} />
    </section>
  )
}

function StatusPill({ status }: { status: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-zinc-100 px-2.5 py-0.5 text-xs text-zinc-700">
      <span className={cn('size-1.5 rounded-full', statusTone(status))} />
      {status}
    </span>
  )
}

function ModelSelectorValue({ mode, options }: { mode?: string | null; options: string[] }) {
  const update = useDreamPreferencesUpdate()
  const [open, setOpen] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)
  const fallbackMode = options.includes('reasoning') ? 'reasoning' : options[0] || 'reasoning'
  const value = mode && options.includes(mode) ? mode : fallbackMode
  const currentProvider = providerForChatModel(value)
  const thinking = chatModelIsThinking(value)

  useEffect(() => {
    if (!open) return
    const handler = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [open])

  const changeMode = async (nextMode: string) => {
    if (!nextMode || nextMode === value || update.isPending || !options.includes(nextMode)) return
    try {
      await update.mutateAsync({ mode: nextMode })
      toast.success('Dream model updated')
    } catch (err) {
      const message = err instanceof UserApiError ? err.message : 'Failed to update Dream model.'
      toast.error('Model update failed', { description: message })
    }
  }

  if (options.length === 0) {
    return <span className="truncate">Default</span>
  }

  return (
    <div className="relative" ref={menuRef}>
      <button
        type="button"
        className="group inline-flex max-w-[210px] items-center justify-end gap-1.5 rounded-md px-1.5 py-1 text-xs text-zinc-700 transition-colors hover:bg-zinc-100 disabled:opacity-60"
        aria-label="Dream model"
        onClick={() => setOpen((prev) => !prev)}
        disabled={update.isPending}
      >
        <span className="truncate">{currentProvider.label}</span>
        {thinking ? <span className="shrink-0 text-zinc-400">Thinking</span> : null}
        <ChevronDown
          className={cn(
            'size-3 shrink-0 text-zinc-500 opacity-60 transition-transform',
            open && 'rotate-180'
          )}
          strokeWidth={1.5}
        />
      </button>

      {open ? (
        <div className="absolute right-0 top-full z-50 mt-2 w-52 rounded-xl bg-white p-1 pt-1.5 shadow-[0_12px_40px_-12px_rgba(24,24,27,0.14),0_4px_14px_-6px_rgba(24,24,27,0.07)]">
          <div className="px-2.5 pb-1 pt-0.5 text-[11px] font-normal text-zinc-400">model</div>
          {CHAT_MODEL_PROVIDERS.map((provider) => {
            const available =
              options.includes(provider.fastId) || options.includes(provider.thinkingId)
            if (!available) return null
            const selected = currentProvider.provider === provider.provider
            const providerThinking = selected && thinking
            const nextProviderMode = providerThinking ? provider.thinkingId : provider.fastId
            const thinkingMode = providerThinking ? provider.fastId : provider.thinkingId
            return (
              <div key={provider.provider}>
                <button
                  type="button"
                  onClick={() => {
                    void changeMode(
                      options.includes(nextProviderMode) ? nextProviderMode : provider.fastId
                    )
                    setOpen(false)
                  }}
                  className={cn(
                    'group flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] transition-[background-color,box-shadow] duration-150 ease-out',
                    selected
                      ? 'bg-zinc-100/90 text-zinc-900'
                      : 'text-zinc-600 hover:bg-zinc-50/95 hover:shadow-[0_2px_8px_-2px_rgba(24,24,27,0.08),0_1px_2px_-1px_rgba(24,24,27,0.04)]'
                  )}
                >
                  <span className="shrink-0">{provider.icon(16)}</span>
                  <span className="min-w-0 flex-1 truncate">{provider.label}</span>
                  {selected ? <Check className="size-4 shrink-0 text-zinc-900" /> : null}
                </button>
                {selected ? (
                  <div className="ml-7 flex items-center justify-between px-3 py-2">
                    <span className="text-[12px] text-zinc-400">Thinking</span>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={providerThinking}
                      onClick={(event) => {
                        event.stopPropagation()
                        if (options.includes(thinkingMode)) void changeMode(thinkingMode)
                      }}
                      className={cn(
                        'relative h-5 w-9 rounded-full transition-colors duration-150',
                        providerThinking ? 'bg-zinc-600' : 'bg-zinc-200',
                        !options.includes(thinkingMode) && 'opacity-50'
                      )}
                      disabled={!options.includes(thinkingMode)}
                    >
                      <span
                        className={cn(
                          'absolute left-0.5 top-0.5 size-4 rounded-full bg-white shadow-sm transition-transform duration-150',
                          providerThinking && 'translate-x-4'
                        )}
                      />
                    </button>
                  </div>
                ) : null}
              </div>
            )
          })}
        </div>
      ) : null}
    </div>
  )
}

function StatusRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-5 text-xs leading-5">
      <span className="text-zinc-500">{label}</span>
      <span className="flex min-w-0 max-w-[190px] justify-end text-right text-zinc-800">
        {typeof value === 'string' ? <span className="truncate">{value}</span> : value}
      </span>
    </div>
  )
}

function DreamStatusPanel({
  userId,
  activeRun,
  lastRun,
}: {
  userId: string | null
  activeRun: DreamRunSummary | null | undefined
  lastRun: DreamRunSummary | null
}) {
  const status = useDreamStatus(userId)
  const data = status.data
  const displayStatus = !data?.enabled
    ? 'Idle'
    : activeRun?.status === 'running' || activeRun?.status === 'queued'
      ? 'Running'
      : lastRun?.status === 'error'
        ? 'Error'
        : 'Active'
  const statusLabel = status.isLoading ? 'Loading' : displayStatus

  return (
    <section className="space-y-5" data-testid="dream-status-panel">
      <div className="space-y-2.5">
        <h2 className="text-xs font-medium text-zinc-400">Status</h2>
        <StatusRow label="Status" value={<StatusPill status={statusLabel} />} />
        <StatusRow
          label="Next eligible run"
          value={
            data?.next_eligible_at
              ? absoluteTime(data.next_eligible_at)
              : data?.gate_status === 'ok'
                ? 'Now'
                : 'Not scheduled'
          }
        />
        <StatusRow
          label="Last ran"
          value={lastRun?.completed_at ? absoluteTime(lastRun.completed_at) : 'Never'}
        />
      </div>

      <div className="space-y-2.5">
        <h2 className="text-xs font-medium text-zinc-400">Details</h2>
        <StatusRow
          label="Interval"
          value={data ? compactInterval(data.loop_interval_seconds) : '—'}
        />
        <StatusRow label="Minimum evidence" value={data ? String(data.min_sessions) : '—'} />
        <StatusRow
          label="Model"
          value={<ModelSelectorValue mode={data?.mode} options={data?.mode_options ?? []} />}
        />
        <StatusRow
          label="New evidence"
          value={
            data
              ? `${data.sessions_since_last} sessions · ${data.pending_candidate_count} profile signals`
              : '—'
          }
        />
        <StatusRow
          label="Gate"
          value={gateCopy(
            data?.gate_status,
            data?.gate_detail,
            data?.sessions_since_last,
            data?.min_sessions
          )}
        />
      </div>
    </section>
  )
}

function RunHistory({
  runs,
  selectedRunId,
  isLoading,
}: {
  runs: DreamRunSummary[]
  selectedRunId: string | null
  isLoading: boolean
}) {
  if (isLoading) {
    return (
      <section className="space-y-2.5">
        <h2 className="text-xs font-medium text-zinc-400">Previous runs</h2>
        <div className="h-6 rounded bg-zinc-100" />
        <div className="h-6 rounded bg-zinc-100" />
      </section>
    )
  }

  return (
    <section className="space-y-2.5" data-testid="dream-run-history">
      <h2 className="text-xs font-medium text-zinc-400">Previous runs</h2>
      {runs.length === 0 ? (
        <div className="text-xs text-zinc-500">No Dream runs yet.</div>
      ) : (
        <div className="space-y-1">
          {runs.map((run) => {
            const selected = run.id === selectedRunId
            return (
              <Link
                key={run.id}
                to={`/memory/dream/runs/${run.id}`}
                className={cn(
                  'flex h-7 w-full items-center gap-2 rounded-md px-1 text-left text-xs transition-colors hover:bg-zinc-100',
                  selected && 'bg-zinc-100'
                )}
                data-testid={`dream-history-row-${run.id}`}
              >
                {runIcon(run.status, selected)}
                <span
                  className={cn(
                    'min-w-0 flex-1 truncate',
                    selected ? 'text-zinc-950' : 'text-zinc-700'
                  )}
                >
                  Dream
                </span>
                <span className="min-w-0 max-w-[96px] truncate text-zinc-400">{run.trigger}</span>
                <span className="shrink-0 tabular-nums text-zinc-400">
                  {relativeTime(run.completed_at ?? run.created_at)}
                </span>
              </Link>
            )
          })}
        </div>
      )}
    </section>
  )
}

export function DreamMemoryPage() {
  const { me } = useUserAuth()
  const userId = me?.id ?? null
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)

  const dreamProfile = useDreamProfile(userId, { enabled: Boolean(userId) })
  const activeRuns = useDreamRuns(
    { limit: 1, status: 'active' },
    { enabled: Boolean(userId), refetchInterval: 10_000 }
  )
  const history = useDreamRuns({ limit: 12 }, { enabled: Boolean(userId), refetchInterval: 15_000 })
  const createRun = useDreamRunCreate()

  const profile = dreamProfile.data ?? null
  const activeRun = activeRuns.data?.runs[0] ?? null
  const runs = history.data?.runs ?? []
  const lastRun = useMemo(
    () => runs.find((run) => TERMINAL_RUN_STATUSES.has(run.status)) ?? runs[0] ?? null,
    [runs]
  )

  useEffect(() => {
    if (!selectedRunId && activeRun?.id) setSelectedRunId(activeRun.id)
  }, [activeRun?.id, selectedRunId])

  const runNow = async () => {
    if (!userId || createRun.isPending) return
    try {
      const response = await createRun.mutateAsync({ force: true })
      setSelectedRunId(response.run.id)
      toast.success('Dream run started')
    } catch (err) {
      const message = err instanceof UserApiError ? err.message : 'Failed to start Dream run.'
      toast.error('Dream run failed', { description: message })
    }
  }

  return (
    <div className="flex h-full w-full flex-col bg-[#fbfbfa]">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Memory', to: '/memory' }, { label: 'Dream' }]}
        actions={
          <Button
            type="button"
            size="sm"
            className="gap-1 px-2 text-[11px] leading-none [&_svg]:size-3"
            onClick={() => void runNow()}
            disabled={!userId || createRun.isPending}
            data-testid="dream-run-now"
          >
            {createRun.isPending ? (
              <Loader2 className="size-3 animate-spin" />
            ) : (
              <Play className="size-3" />
            )}
            Run now
          </Button>
        }
      />
      <div className="grid min-h-0 flex-1 overflow-hidden lg:grid-cols-[minmax(0,1fr)_380px]">
        <main className="min-h-0 overflow-y-auto border-r border-zinc-200/80 px-6">
          {!userId ? (
            <section className="mx-auto max-w-3xl py-12 text-sm text-zinc-500">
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
        <aside className="min-h-0 overflow-y-auto bg-white px-6 py-8">
          <div className="space-y-9">
            <DreamStatusPanel userId={userId} activeRun={activeRun} lastRun={lastRun} />
            <RunHistory runs={runs} selectedRunId={selectedRunId} isLoading={history.isLoading} />
            <button
              type="button"
              className="inline-flex items-center gap-2 text-xs text-zinc-500 hover:text-zinc-900"
              onClick={() => {
                void dreamProfile.refetch()
                void activeRuns.refetch()
                void history.refetch()
              }}
            >
              <RotateCcw className="size-3" />
              Refresh Dream data
            </button>
          </div>
        </aside>
      </div>
    </div>
  )
}
