import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { Button } from '@/components/ui/Button'
import { useUserAuth } from '@/contexts/UserAuthContext'
import {
  type DreamProfilePatchItem,
  type DreamProfileResponse,
  useDreamProfile,
  useDreamProfilePatch,
} from '@/hooks/useCuratedMemory'
import { UserApiError } from '@/lib/userClient'
import { ArrowRight01Icon, WorkflowCircle06Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { formatDistanceToNow, parseISO } from 'date-fns'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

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

export function DreamMemoryPage() {
  const { me } = useUserAuth()
  const userId = me?.id ?? null
  const dreamProfile = useDreamProfile(userId, { enabled: Boolean(userId) })
  const profile = dreamProfile.data ?? null

  return (
    <div className="flex h-full w-full flex-col bg-[#fbfbfa]">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Memory', to: '/memory' }, { label: 'Dream' }]}
        actions={
          <Button
            type="button"
            variant="outline"
            size="sm"
            asChild
            data-testid="dream-automation-link"
          >
            <Link to="/automations">
              <HugeiconsIcon icon={WorkflowCircle06Icon} size={13} strokeWidth={1.7} />
              Manage automation
            </Link>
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
          <div className="rounded-[16px] bg-stone-100 px-5 py-5">
            <span className="flex size-8 items-center justify-center rounded-full bg-white text-stone-600">
              <HugeiconsIcon icon={WorkflowCircle06Icon} size={16} strokeWidth={1.6} />
            </span>
            <h2 className="mt-4 text-[13px] font-semibold text-zinc-900">
              Dream now runs through Automations
            </h2>
            <p className="mt-2 text-[11px] leading-5 text-zinc-500">
              Its schedule, model, skills, and run history now use the same persisted session and
              review queue as Chat. This page only edits the profile Dream maintains.
            </p>
            <Link
              to="/automations"
              className="mt-4 inline-flex items-center gap-1.5 text-[11px] font-medium text-zinc-700 hover:text-zinc-950"
            >
              Open Automations
              <HugeiconsIcon icon={ArrowRight01Icon} size={12} strokeWidth={1.7} />
            </Link>
          </div>
        </aside>
      </div>
    </div>
  )
}
