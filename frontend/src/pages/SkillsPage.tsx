import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { Switch } from '@/components/ui/switch'
import { cn } from '@/lib/utils'
import { ApiError, customFetch } from '@/shared/api'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { MoreVertical, Plus, Search } from 'lucide-react'
import { useCallback, useMemo, useState } from 'react'

type SkillCatalogItem = {
  id: string
  displayName: string
  description: string
  whenToUse: string
  allowedTools: string[]
  enabledByDefault: boolean
  userEnabled: boolean
}

type SkillCatalogResponse = { items: SkillCatalogItem[] }

type UserSkillPreferences = { disabledIds: string[]; version: number }

type SkillFilter = 'all' | 'my' | 'org' | 'example'

const FILTERS: { id: SkillFilter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'my', label: 'My skills' },
  { id: 'org', label: 'Org skills' },
  { id: 'example', label: 'Example skills' },
]

const SKILL_SKELETON_KEYS = [
  'skill-skeleton-a',
  'skill-skeleton-b',
  'skill-skeleton-c',
  'skill-skeleton-d',
  'skill-skeleton-e',
  'skill-skeleton-f',
  'skill-skeleton-g',
  'skill-skeleton-h',
]

function mapCatalogItem(raw: Record<string, unknown>): SkillCatalogItem {
  const tools = raw.allowed_tools
  return {
    id: String(raw.id ?? ''),
    displayName: String(raw.display_name ?? ''),
    description: String(raw.description ?? ''),
    whenToUse: String(raw.when_to_use ?? ''),
    allowedTools: Array.isArray(tools) ? tools.map((t) => String(t)) : [],
    enabledByDefault: Boolean(raw.enabled_by_default),
    userEnabled: Boolean(raw.user_enabled),
  }
}

async function fetchCatalog(): Promise<SkillCatalogResponse> {
  const raw = await customFetch<{ items: Record<string, unknown>[] }>('/agents/skills/catalog', {
    method: 'GET',
  })
  return { items: raw.items.map(mapCatalogItem) }
}

async function fetchPreferences(): Promise<UserSkillPreferences> {
  const raw = await customFetch<Record<string, unknown>>('/agents/skills/preferences', {
    method: 'GET',
  })
  const disabled = raw.disabled_ids
  return {
    disabledIds: Array.isArray(disabled) ? disabled.map((x) => String(x)) : [],
    version: typeof raw.version === 'number' ? raw.version : 1,
  }
}

async function putPreferences(body: { disabledIds: string[] }): Promise<UserSkillPreferences> {
  // biome-ignore lint/style/useNamingConvention: OpenAPI request body uses snake_case keys
  const wireBody = { disabled_ids: body.disabledIds }
  const raw = await customFetch<Record<string, unknown>>('/agents/skills/preferences', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: wireBody,
  })
  const disabled = raw.disabled_ids
  return {
    disabledIds: Array.isArray(disabled) ? disabled.map((x) => String(x)) : [],
    version: typeof raw.version === 'number' ? raw.version : 1,
  }
}

function getSkillSummary(item: SkillCatalogItem): string {
  const summary = [item.description, item.whenToUse].filter(Boolean).join(' ')
  return summary || 'No description provided.'
}

function matchesFilter(item: SkillCatalogItem, filter: SkillFilter): boolean {
  if (filter === 'my') return item.userEnabled
  if (filter === 'org') return item.enabledByDefault
  if (filter === 'example') return !item.enabledByDefault
  return true
}

function SkillCard({
  item,
  disabled,
  onToggle,
}: {
  item: SkillCatalogItem
  disabled: boolean
  onToggle: (skillId: string, nextOn: boolean) => void
}) {
  const checked = item.userEnabled
  const summary = getSkillSummary(item)

  return (
    <article className="group relative min-h-[118px] rounded-[20px] bg-white px-5 py-5 shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_10px_28px_rgba(0,0,0,0.035)] transition-[box-shadow,transform] duration-200 ease-[cubic-bezier(0.2,0,0,1)] hover:-translate-y-0.5 hover:shadow-[0_0_0_1px_rgba(0,0,0,0.1),0_16px_34px_rgba(0,0,0,0.06)]">
      <div className="flex min-w-0 items-start gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <h2 className="truncate text-[17px] font-semibold leading-tight tracking-[-0.02em] text-zinc-900 [text-wrap:balance]">
              {item.displayName || item.id}
            </h2>
            {!checked ? (
              <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[11px] font-medium text-zinc-500">
                Off
              </span>
            ) : null}
          </div>
          <p className="mt-2 line-clamp-2 max-w-[64ch] text-[14px] leading-snug text-zinc-600 [text-wrap:pretty]">
            {summary}
          </p>
          {item.allowedTools.length > 0 ? (
            <p className="mt-3 truncate text-[11px] font-medium tracking-[-0.01em] text-zinc-400">
              {item.allowedTools.slice(0, 4).join(' · ')}
            </p>
          ) : null}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Switch
            checked={checked}
            disabled={disabled || !item.enabledByDefault}
            onCheckedChange={(on) => onToggle(item.id, on)}
            aria-label={`Toggle ${item.id}`}
          />
          <button
            type="button"
            className="inline-flex size-10 items-center justify-center rounded-full text-zinc-400 transition-[background-color,color,transform] duration-150 active:scale-[0.96] hover:bg-zinc-100 hover:text-zinc-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
            aria-label={`${item.id} actions`}
          >
            <MoreVertical className="size-4" aria-hidden />
          </button>
        </div>
      </div>
    </article>
  )
}

function SkillCardSkeleton() {
  return (
    <div className="min-h-[118px] rounded-[20px] bg-white px-5 py-5 shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_10px_28px_rgba(0,0,0,0.035)]">
      <div className="h-4 w-36 rounded-full bg-zinc-200/80" />
      <div className="mt-4 h-3 w-11/12 rounded-full bg-zinc-100" />
      <div className="mt-2 h-3 w-8/12 rounded-full bg-zinc-100" />
    </div>
  )
}

export function SkillsPage() {
  const qc = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [searchQuery, setSearchQuery] = useState('')
  const [activeFilter, setActiveFilter] = useState<SkillFilter>('all')

  const catalogQuery = useQuery({
    queryKey: ['skills', 'catalog'],
    queryFn: fetchCatalog,
  })

  const prefsQuery = useQuery({
    queryKey: ['skills', 'preferences'],
    queryFn: fetchPreferences,
  })

  const savePrefs = useMutation({
    mutationFn: putPreferences,
    onSuccess: () => {
      setError(null)
      void qc.invalidateQueries({ queryKey: ['skills'] })
    },
    onError: (e: unknown) => {
      if (e instanceof ApiError && e.status === 503) {
        setError('Preferences storage is unavailable. Try again later.')
        return
      }
      setError(e instanceof Error ? e.message : 'Failed to save preferences')
    },
  })

  const disabledSet = useMemo(
    () => new Set(prefsQuery.data?.disabledIds ?? []),
    [prefsQuery.data?.disabledIds]
  )

  const toggleSkill = useCallback(
    (skillId: string, nextOn: boolean) => {
      const next = new Set(disabledSet)
      if (nextOn) {
        next.delete(skillId)
      } else {
        next.add(skillId)
      }
      savePrefs.mutate({ disabledIds: [...next] })
    },
    [disabledSet, savePrefs]
  )

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return (catalogQuery.data?.items ?? []).filter((item) => {
      if (!matchesFilter(item, activeFilter)) return false
      if (!q) return true
      return [item.id, item.displayName, item.description, item.whenToUse]
        .join(' ')
        .toLowerCase()
        .includes(q)
    })
  }, [activeFilter, catalogQuery.data?.items, searchQuery])

  const loading = catalogQuery.isLoading || prefsQuery.isLoading

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-[#fbfaf8] text-zinc-900 antialiased">
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex w-full max-w-[1720px] flex-col px-8 py-12 md:px-14 lg:px-20">
          <header className="grid gap-8 md:grid-cols-[minmax(0,1fr)_minmax(320px,420px)] md:items-start">
            <div className="min-w-0">
              <h1 className="text-[28px] font-semibold leading-tight tracking-[-0.03em] text-zinc-900 [text-wrap:balance]">
                Skills
              </h1>
              <p className="mt-2 max-w-3xl text-[17px] leading-snug text-zinc-600 [text-wrap:pretty]">
                Extend what Vestry can do with reusable capabilities.{' '}
                <span className="font-medium text-teal-700">Learn more</span>
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                {FILTERS.map((filter) => {
                  const selected = activeFilter === filter.id
                  return (
                    <button
                      key={filter.id}
                      type="button"
                      className={cn(
                        'inline-flex min-h-10 items-center rounded-full px-5 text-[15px] font-semibold transition-[background-color,box-shadow,color,transform] duration-150 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
                        selected
                          ? 'bg-zinc-200/80 text-zinc-900 shadow-[inset_0_0_0_1px_rgba(0,0,0,0.03)]'
                          : 'bg-white text-zinc-700 shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_4px_14px_rgba(0,0,0,0.025)] hover:bg-zinc-50'
                      )}
                      aria-pressed={selected}
                      onClick={() => setActiveFilter(filter.id)}
                    >
                      {filter.label}
                    </button>
                  )
                })}
              </div>
            </div>

            <div className="flex min-w-0 flex-col items-stretch gap-7 md:items-end">
              <div className="relative w-full">
                <Search
                  className="pointer-events-none absolute left-5 top-1/2 size-5 -translate-y-1/2 text-zinc-500"
                  aria-hidden
                />
                <Input
                  type="search"
                  value={searchQuery}
                  onChange={(event) => setSearchQuery(event.target.value)}
                  placeholder="Search skills"
                  className="h-[58px] rounded-full border-0 bg-white pl-14 pr-5 text-[17px] shadow-[0_0_0_1px_rgba(0,0,0,0.13),0_8px_22px_rgba(0,0,0,0.035)] focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-0 [&::-webkit-search-cancel-button]:appearance-none [&::-webkit-search-decoration]:appearance-none"
                  aria-label="Search skills"
                />
              </div>
              <div className="flex w-full items-center justify-end gap-3">
                <Button
                  type="button"
                  variant="outline"
                  className="h-10 rounded-full bg-white px-5 text-[15px] font-semibold shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_6px_16px_rgba(0,0,0,0.03)]"
                  disabled={savePrefs.isPending}
                  onClick={() => savePrefs.mutate({ disabledIds: [] })}
                >
                  Reset defaults
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  className="h-10 rounded-full bg-white px-5 text-[15px] font-semibold shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_6px_16px_rgba(0,0,0,0.03)]"
                >
                  <Plus className="size-4" aria-hidden />
                  Create skill
                </Button>
              </div>
            </div>
          </header>

          {error ? (
            <div
              className="mt-8 rounded-[16px] bg-red-50 px-4 py-3 text-[14px] text-red-700 shadow-[0_0_0_1px_rgba(220,38,38,0.12)]"
              role="alert"
            >
              {error}
            </div>
          ) : null}

          <section className="mt-8 grid grid-cols-1 gap-6 lg:grid-cols-2">
            {loading
              ? SKILL_SKELETON_KEYS.map((key) => <SkillCardSkeleton key={key} />)
              : filteredItems.map((item) => (
                  <SkillCard
                    key={item.id}
                    item={item}
                    disabled={savePrefs.isPending}
                    onToggle={toggleSkill}
                  />
                ))}
          </section>

          {!loading && filteredItems.length === 0 ? (
            <div className="mt-12 rounded-[20px] bg-white p-8 text-center shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_10px_28px_rgba(0,0,0,0.035)]">
              <p className="text-[15px] font-medium text-zinc-800">No skills found</p>
              <p className="mt-1 text-[14px] text-zinc-500">Try a different filter or search term.</p>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  )
}
