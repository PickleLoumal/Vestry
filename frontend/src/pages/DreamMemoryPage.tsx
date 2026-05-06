import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { Button } from '@/components/ui/Button'
import { useUserAuth } from '@/contexts/UserAuthContext'
import {
  type DreamRunSummary,
  useCuratedCreate,
  useCuratedEdit,
  useCuratedList,
  useDreamPreferencesUpdate,
  useDreamRunCreate,
  useDreamRuns,
  useDreamStatus,
} from '@/hooks/useCuratedMemory'
import { UserApiError } from '@/lib/userClient'
import { cn } from '@/lib/utils'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { CodeNode } from '@lexical/code-core'
import { LinkNode } from '@lexical/link'
import { ListItemNode, ListNode } from '@lexical/list'
import {
  $convertFromMarkdownString,
  $convertToMarkdownString,
  type Transformer,
} from '@lexical/markdown'
import { LexicalComposer } from '@lexical/react/LexicalComposer'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { ContentEditable } from '@lexical/react/LexicalContentEditable'
import { LexicalErrorBoundary } from '@lexical/react/LexicalErrorBoundary'
import { HistoryPlugin } from '@lexical/react/LexicalHistoryPlugin'
import { HorizontalRuleNode } from '@lexical/react/LexicalHorizontalRuleNode'
import { LinkPlugin } from '@lexical/react/LexicalLinkPlugin'
import { ListPlugin } from '@lexical/react/LexicalListPlugin'
import {
  DEFAULT_TRANSFORMERS as DEFAULT_MARKDOWN_TRANSFORMERS,
  MarkdownShortcutPlugin,
} from '@lexical/react/LexicalMarkdownShortcutPlugin'
import { OnChangePlugin } from '@lexical/react/LexicalOnChangePlugin'
import { RichTextPlugin } from '@lexical/react/LexicalRichTextPlugin'
import { HeadingNode, QuoteNode } from '@lexical/rich-text'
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
const DEFAULT_PROFILE_TITLE = 'User profile'
const DREAM_MARKDOWN_TRANSFORMERS: Transformer[] = DEFAULT_MARKDOWN_TRANSFORMERS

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

function latestProfile(memories: CuratedMemoryItem[]): CuratedMemoryItem | null {
  return memories[0] ?? null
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
  if (status === 'too_few_sessions') {
    const remaining =
      typeof sessionsSinceLast === 'number' && typeof minSessions === 'number'
        ? Math.max(0, minSessions - sessionsSinceLast)
        : null
    return remaining && remaining > 0
      ? `Too few sessions · ${remaining} more needed`
      : 'Too few sessions'
  }
  return detail ? `${status} · ${detail}` : status
}

function MarkdownResetPlugin({ markdown, resetKey }: { markdown: string; resetKey: string }) {
  const [editor] = useLexicalComposerContext()
  const markdownRef = useRef(markdown)
  markdownRef.current = markdown
  useEffect(() => {
    void resetKey
    editor.update(() => {
      $convertFromMarkdownString(markdownRef.current || '', DREAM_MARKDOWN_TRANSFORMERS)
    })
  }, [editor, resetKey])
  return null
}

function MarkdownChangePlugin({ onChange }: { onChange: (markdown: string) => void }) {
  return (
    <OnChangePlugin
      onChange={(editorState) => {
        editorState.read(() => {
          onChange($convertToMarkdownString(DREAM_MARKDOWN_TRANSFORMERS).trim())
        })
      }}
    />
  )
}

function MarkdownPlaceholder() {
  return (
    <div className="pointer-events-none absolute left-0 top-0 text-[15px] leading-7 text-zinc-300">
      Start writing the Dream-maintained profile...
    </div>
  )
}

function MarkdownWysiwygEditor({
  markdown,
  resetKey,
  onMarkdownChange,
}: {
  markdown: string
  resetKey: string
  onMarkdownChange: (markdown: string) => void
}) {
  const initialConfig = {
    namespace: `DreamProfileEditor:${resetKey}`,
    nodes: [HeadingNode, QuoteNode, ListNode, ListItemNode, LinkNode, HorizontalRuleNode, CodeNode],
    editorState: () => {
      if (markdown.trim()) {
        $convertFromMarkdownString(markdown, DREAM_MARKDOWN_TRANSFORMERS)
      }
    },
    onError(error: Error) {
      throw error
    },
  }

  return (
    <LexicalComposer key={resetKey} initialConfig={initialConfig}>
      <div
        className="relative min-h-[520px]"
        data-testid="dream-profile-body-editor"
        onInputCapture={(event) => {
          const target = event.target
          if (!(target instanceof HTMLElement)) return
          if (!target.matches('[data-testid="dream-profile-body"]')) return
          const nextText = target.textContent?.trim() ?? ''
          if (nextText) onMarkdownChange(nextText)
        }}
      >
        <RichTextPlugin
          contentEditable={
            <ContentEditable
              className="prose prose-zinc min-h-[520px] max-w-none text-[15px] leading-7 text-zinc-800 outline-none focus:outline-none focus-visible:outline-none prose-headings:font-semibold prose-headings:tracking-normal prose-h1:text-2xl prose-h2:text-xl prose-h3:text-lg prose-p:my-3 prose-ul:my-3 prose-ol:my-3 prose-li:my-1 prose-code:rounded prose-code:bg-zinc-100 prose-code:px-1 prose-code:py-0.5 prose-code:text-[13px] prose-hr:my-6 prose-hr:border-zinc-200"
              data-testid="dream-profile-body"
              spellCheck
            />
          }
          placeholder={<MarkdownPlaceholder />}
          ErrorBoundary={LexicalErrorBoundary}
        />
        <HistoryPlugin />
        <ListPlugin />
        <LinkPlugin />
        <MarkdownShortcutPlugin transformers={DREAM_MARKDOWN_TRANSFORMERS} />
        <MarkdownResetPlugin markdown={markdown} resetKey={resetKey} />
        <MarkdownChangePlugin onChange={onMarkdownChange} />
      </div>
    </LexicalComposer>
  )
}

function ProfileEditor({
  profile,
  isLoading,
  error,
}: {
  profile: CuratedMemoryItem | null
  isLoading: boolean
  error: unknown
}) {
  const createProfile = useCuratedCreate()
  const editProfile = useCuratedEdit()
  const [title, setTitle] = useState(DEFAULT_PROFILE_TITLE)
  const [body, setBody] = useState('')
  const [editorResetToken, setEditorResetToken] = useState(0)
  const [draftProfileId, setDraftProfileId] = useState<string | null>(null)
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle')
  const lastAutosavedDraftRef = useRef<string | null>(null)

  useEffect(() => {
    setTitle(profile?.title || DEFAULT_PROFILE_TITLE)
    setBody(profile?.body || '')
    setDraftProfileId(profile?.id ?? null)
    setSaveState('idle')
    lastAutosavedDraftRef.current = null
    setEditorResetToken((token) => token + 1)
  }, [profile?.id, profile?.title, profile?.body])

  const cleanTitle = title.trim()
  const cleanBody = body.trim()
  const dirty =
    cleanTitle !== (profile?.title || DEFAULT_PROFILE_TITLE) || cleanBody !== (profile?.body || '')
  const canSave = cleanTitle.length > 0 && cleanBody.length > 0 && dirty
  const saving = createProfile.isPending || editProfile.isPending
  const effectiveProfileId = profile?.id ?? draftProfileId

  const save = useCallback(async () => {
    if (!canSave || saving) return
    const draftKey = `${effectiveProfileId ?? 'new'}:${cleanTitle}\n${cleanBody}`
    if (lastAutosavedDraftRef.current === draftKey) return
    try {
      setSaveState('saving')
      if (effectiveProfileId) {
        await editProfile.mutateAsync({
          memory_id: effectiveProfileId,
          payload: {
            new_title: cleanTitle,
            new_body: cleanBody,
            confidence: profile?.confidence || 0.85,
          },
        })
      } else {
        const response = await createProfile.mutateAsync({
          payload: {
            memory_type: 'user_profile',
            title: cleanTitle,
            body: cleanBody,
            confidence: 0.85,
          },
        })
        setDraftProfileId(response.memory.id)
      }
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
    createProfile,
    editProfile,
    effectiveProfileId,
    profile?.confidence,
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
    }, 700)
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
          {profile?.updated_at ? (
            <div className="mt-3 text-xs text-zinc-500">
              Updated {relativeTime(profile.updated_at)}
            </div>
          ) : saveState === 'saving' ? (
            <div className="mt-3 text-xs text-zinc-500">Saving...</div>
          ) : saveState === 'saved' ? (
            <div className="mt-3 text-xs text-zinc-500">Saved</div>
          ) : saveState === 'error' ? (
            <div className="mt-3 text-xs text-red-600">Autosave failed</div>
          ) : null}
        </div>
        <div className="w-24 shrink-0 text-right text-xs text-zinc-400">
          {saveState === 'saving' ? 'Saving...' : saveState === 'error' ? 'Not saved' : null}
        </div>
      </div>

      <MarkdownWysiwygEditor
        markdown={body}
        resetKey={`${profile?.id ?? 'new'}:${editorResetToken}`}
        onMarkdownChange={setBody}
      />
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
        <StatusRow label="Minimum sessions" value={data ? String(data.min_sessions) : '—'} />
        <StatusRow
          label="Model"
          value={<ModelSelectorValue mode={data?.mode} options={data?.mode_options ?? []} />}
        />
        <StatusRow
          label="Pending signals"
          value={
            data
              ? `${data.pending_signal_count} signals · ${data.pending_candidate_count} candidates`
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

  const profileList = useCuratedList(
    { memory_type: 'user_profile', limit: 1 },
    { enabled: Boolean(userId) }
  )
  const activeRuns = useDreamRuns(
    { limit: 1, status: 'active' },
    { enabled: Boolean(userId), refetchInterval: 10_000 }
  )
  const history = useDreamRuns({ limit: 12 }, { enabled: Boolean(userId), refetchInterval: 15_000 })
  const createRun = useDreamRunCreate()

  const profile = latestProfile(profileList.data?.memories ?? [])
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
              isLoading={profileList.isLoading}
              error={profileList.error}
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
                void profileList.refetch()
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
