import { Button } from '@/components/ui/Button'
import { Card, CardContent } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { cn } from '@/lib/utils'
import { ApiError, customFetch } from '@/shared/api'
import { ArrowReloadHorizontalIcon, Search01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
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

type SkillStatusFilter = 'all' | 'enabled' | 'default' | 'optional'

type SkillDomainId =
  | 'all'
  | 'psychology'
  | 'personal_finance'
  | 'finance'
  | 'investing'
  | 'markets'
  | 'travel'
  | 'reasoning'
  | 'general'

type SkillDomain = {
  id: Exclude<SkillDomainId, 'all'>
  label: string
  description: string
  matches: (item: SkillCatalogItem, text: string) => boolean
}

type SkillWithDomain = {
  item: SkillCatalogItem
  domain: SkillDomain
}

const STATUS_FILTERS: { id: SkillStatusFilter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'enabled', label: 'Enabled' },
  { id: 'default', label: 'Default-on' },
  { id: 'optional', label: 'Optional' },
]

const SKILL_SKELETON_KEYS = [
  'skill-skeleton-a',
  'skill-skeleton-b',
  'skill-skeleton-c',
  'skill-skeleton-d',
  'skill-skeleton-e',
  'skill-skeleton-f',
]

const GENERAL_DOMAIN: SkillDomain = {
  id: 'general',
  label: 'General',
  description: 'General-purpose skills that do not fit a specialized domain.',
  matches: () => true,
}

const DOMAIN_DEFINITIONS: SkillDomain[] = [
  {
    id: 'psychology',
    label: 'Psychology',
    description: 'Mental health, motivation, emotional literacy, and behavior design.',
    matches: (item, text) =>
      item.id.startsWith('psy-') ||
      includesAny(text, [
        'psychology',
        'mental health',
        'trauma',
        'motivation',
        'emotional literacy',
        'self-efficacy',
        'metacognitive',
        'wellbeing',
      ]),
  },
  {
    id: 'personal_finance',
    label: 'Personal finance',
    description: 'Budgeting, saving, spending, tax, and household finance workflows.',
    matches: (item, text) =>
      item.id.startsWith('pf-') ||
      item.id.startsWith('budget-') ||
      includesAny(text, [
        'budget',
        'saving',
        'spending',
        'personal finance',
        'cash flow',
        'tax',
        'retirement',
        'debt',
      ]),
  },
  {
    id: 'finance',
    label: 'Finance',
    description: 'Models, valuation, accounting, memos, and professional finance output.',
    matches: (item, text) =>
      item.id.startsWith('fs-') ||
      item.id.startsWith('office-') ||
      includesAny(text, [
        'dcf',
        'valuation',
        'wacc',
        'financial model',
        'financial statement',
        'accounting',
        'investment memo',
      ]),
  },
  {
    id: 'investing',
    label: 'Investing',
    description: 'Equity research, portfolio work, investor methods, and trade analysis.',
    matches: (item, text) =>
      item.id.startsWith('inv-') ||
      item.id.startsWith('lb-') ||
      includesAny(text, [
        'invest',
        'portfolio',
        'equity',
        'stock',
        'options',
        'dividend',
        'graham',
        'buffett',
      ]),
  },
  {
    id: 'markets',
    label: 'Markets & data',
    description: 'Market data retrieval, earnings work, liquidity, and analytical lookups.',
    matches: (item, text) =>
      item.id.startsWith('mkt-') ||
      item.id.startsWith('data-') ||
      includesAny(text, ['market', 'earnings', 'liquidity', 'estimate', 'sec filing', 'yahoo']),
  },
  {
    id: 'travel',
    label: 'Travel',
    description: 'Trip planning, destination costs, recovery plans, and travel budgets.',
    matches: (item, text) => item.id.startsWith('travel-') || includesAny(text, ['travel', 'trip']),
  },
  {
    id: 'reasoning',
    label: 'Reasoning',
    description: 'Fact citation, verification, and structured reasoning helpers.',
    matches: (item, text) =>
      item.id.startsWith('fact-') ||
      item.id.startsWith('chain-') ||
      includesAny(text, ['citation', 'verification', 'reasoning', 'evidence']),
  },
]

function includesAny(text: string, terms: string[]): boolean {
  return terms.some((term) => text.includes(term))
}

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
  return item.description || item.whenToUse || 'No description provided.'
}

function getSearchText(item: SkillCatalogItem): string {
  return [item.id, item.displayName, item.description, item.whenToUse].join(' ').toLowerCase()
}

function getSkillDomain(item: SkillCatalogItem): SkillDomain {
  const text = getSearchText(item)
  return DOMAIN_DEFINITIONS.find((domain) => domain.matches(item, text)) ?? GENERAL_DOMAIN
}

function matchesStatusFilter(item: SkillCatalogItem, filter: SkillStatusFilter): boolean {
  if (filter === 'enabled') return item.userEnabled
  if (filter === 'default') return item.enabledByDefault
  if (filter === 'optional') return !item.enabledByDefault
  return true
}

function getToolSummary(item: SkillCatalogItem): string {
  if (item.allowedTools.length === 0) return 'No dedicated tools'
  const visibleTools = item.allowedTools.slice(0, 4).join(' · ')
  const remaining = item.allowedTools.length - 4
  return remaining > 0 ? `${visibleTools} · +${remaining}` : visibleTools
}

function groupByDomain(
  items: SkillWithDomain[]
): { domain: SkillDomain; items: SkillWithDomain[] }[] {
  const groups = new Map<SkillDomainId, { domain: SkillDomain; items: SkillWithDomain[] }>()

  for (const entry of items) {
    const current = groups.get(entry.domain.id)
    if (current) {
      current.items.push(entry)
    } else {
      groups.set(entry.domain.id, { domain: entry.domain, items: [entry] })
    }
  }

  return [...groups.values()]
}

export function SkillsPage() {
  const qc = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [searchQuery, setSearchQuery] = useState('')
  const [activeStatus, setActiveStatus] = useState<SkillStatusFilter>('all')
  const [activeDomain, setActiveDomain] = useState<SkillDomainId>('all')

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

  const skillsWithDomains = useMemo(
    () =>
      (catalogQuery.data?.items ?? []).map((item) => ({
        item,
        domain: getSkillDomain(item),
      })),
    [catalogQuery.data?.items]
  )

  const domainCounts = useMemo(() => {
    const counts = new Map<SkillDomainId, number>()
    for (const entry of skillsWithDomains) {
      counts.set(entry.domain.id, (counts.get(entry.domain.id) ?? 0) + 1)
    }
    return counts
  }, [skillsWithDomains])

  const domainOptions = useMemo(() => {
    const activeDefinitions = [...DOMAIN_DEFINITIONS, GENERAL_DOMAIN].filter(
      (domain) => (domainCounts.get(domain.id) ?? 0) > 0
    )
    return [
      {
        id: 'all' as const,
        label: 'All domains',
        count: skillsWithDomains.length,
      },
      ...activeDefinitions.map((domain) => ({
        id: domain.id,
        label: domain.label,
        count: domainCounts.get(domain.id) ?? 0,
      })),
    ]
  }, [domainCounts, skillsWithDomains.length])

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return skillsWithDomains.filter(({ item, domain }) => {
      if (activeDomain !== 'all' && domain.id !== activeDomain) return false
      if (!matchesStatusFilter(item, activeStatus)) return false
      if (!q) return true
      return [getSearchText(item), domain.label.toLowerCase()].join(' ').includes(q)
    })
  }, [activeDomain, activeStatus, searchQuery, skillsWithDomains])

  const groupedItems = useMemo(() => groupByDomain(filteredItems), [filteredItems])

  const totalSkills = skillsWithDomains.length
  const enabledSkills = skillsWithDomains.filter(({ item }) => item.userEnabled).length
  const disabledSkills = totalSkills - enabledSkills
  const activeDomainCount = domainOptions.filter((domain) => domain.id !== 'all').length
  const loading = catalogQuery.isLoading || prefsQuery.isLoading

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white text-zinc-950 antialiased">
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex w-full max-w-[1480px] flex-col px-6 py-8 md:px-10 lg:px-12">
          <header className="border-b border-zinc-200 pb-8">
            <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
              <div className="min-w-0">
                <p className="text-xs font-semibold uppercase tracking-[0.16em] text-zinc-500">
                  Agent runtime
                </p>
                <h1 className="mt-2 text-[28px] font-semibold leading-tight tracking-[-0.02em] text-zinc-950">
                  Skills
                </h1>
                <p className="mt-2 max-w-3xl text-[15px] leading-6 text-zinc-600">
                  Manage the runtime skills Vestry can invoke during chat, analysis, and guided
                  workflows.
                </p>
              </div>

              <div className="flex w-full flex-col gap-3 lg:w-[440px]">
                <div className="relative">
                  <HugeiconsIcon
                    icon={Search01Icon}
                    size={16}
                    strokeWidth={1.7}
                    className="pointer-events-none absolute left-3 top-1/2 z-10 -translate-y-1/2 text-zinc-500"
                    aria-hidden
                  />
                  <Input
                    type="search"
                    value={searchQuery}
                    onChange={(event) => setSearchQuery(event.target.value)}
                    placeholder="Search skills"
                    className="h-10 rounded-[10px] border-zinc-200 bg-white pl-9 text-[14px] shadow-none focus-visible:ring-0 focus-visible:ring-offset-0 [&::-webkit-search-cancel-button]:appearance-none [&::-webkit-search-decoration]:appearance-none"
                    aria-label="Search skills"
                  />
                </div>
                <div className="flex justify-end">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={savePrefs.isPending}
                    onClick={() => savePrefs.mutate({ disabledIds: [] })}
                  >
                    <HugeiconsIcon
                      icon={ArrowReloadHorizontalIcon}
                      size={14}
                      strokeWidth={1.7}
                      aria-hidden
                    />
                    Reset defaults
                  </Button>
                </div>
              </div>
            </div>
          </header>

          {error ? (
            <div
              className="mt-6 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
              role="alert"
            >
              {error}
            </div>
          ) : null}

          <section className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {[
              { label: 'Total skills', value: totalSkills },
              { label: 'Enabled', value: enabledSkills },
              { label: 'Disabled', value: disabledSkills },
              { label: 'Domains', value: activeDomainCount },
            ].map((stat) => (
              <Card key={stat.label} className="rounded-lg border-zinc-200 bg-white shadow-none">
                <CardContent className="p-4">
                  <div className="text-[12px] font-medium text-zinc-500">{stat.label}</div>
                  <div className="mt-1 text-2xl font-semibold tracking-[-0.02em] text-zinc-950">
                    {loading ? <Skeleton className="h-7 w-16" /> : stat.value}
                  </div>
                </CardContent>
              </Card>
            ))}
          </section>

          <section className="mt-8 space-y-4" aria-label="Skill filters">
            <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
              <div>
                <h2 className="text-[15px] font-semibold text-zinc-950">Domains</h2>
                <p className="mt-1 text-sm text-zinc-500">
                  Browse skills by the work domain they support.
                </p>
              </div>
              <p className="text-sm text-zinc-500">
                {loading ? 'Loading skills' : `${filteredItems.length} shown`}
              </p>
            </div>

            <div className="flex flex-wrap gap-2">
              {domainOptions.map((domain) => {
                const selected = activeDomain === domain.id
                return (
                  <Button
                    key={domain.id}
                    type="button"
                    variant={selected ? 'secondary' : 'outline'}
                    size="sm"
                    aria-pressed={selected}
                    onClick={() => setActiveDomain(domain.id)}
                    className={cn(
                      'gap-2 rounded-lg',
                      selected ? 'border-zinc-300 bg-zinc-100 text-zinc-950' : 'bg-white'
                    )}
                  >
                    <span>{domain.label}</span>
                    <span className="text-xs text-zinc-500">{domain.count}</span>
                  </Button>
                )
              })}
            </div>

            <div className="flex flex-wrap gap-2 border-t border-zinc-200 pt-4">
              {STATUS_FILTERS.map((filter) => {
                const selected = activeStatus === filter.id
                return (
                  <Button
                    key={filter.id}
                    type="button"
                    variant={selected ? 'secondary' : 'ghost'}
                    size="sm"
                    aria-pressed={selected}
                    onClick={() => setActiveStatus(filter.id)}
                    className={cn(selected && 'bg-zinc-100 text-zinc-950')}
                  >
                    {filter.label}
                  </Button>
                )
              })}
            </div>
          </section>

          <section className="mt-8 space-y-8">
            {loading
              ? SKILL_SKELETON_KEYS.map((key) => (
                  <Skeleton key={key} className="h-[132px] rounded-lg border border-zinc-200" />
                ))
              : groupedItems.map(({ domain, items }) => (
                  <section key={domain.id} aria-labelledby={`skill-domain-${domain.id}`}>
                    <div className="mb-3 flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
                      <div>
                        <h2
                          id={`skill-domain-${domain.id}`}
                          className="text-[17px] font-semibold text-zinc-950"
                        >
                          {domain.label}
                        </h2>
                        <p className="mt-1 text-sm text-zinc-500">{domain.description}</p>
                      </div>
                      <Badge variant="outline" size="sm" className="w-fit border-zinc-200">
                        {items.length} skills
                      </Badge>
                    </div>

                    <div className="divide-y divide-zinc-200 rounded-lg border border-zinc-200 bg-white">
                      {items.map(({ item }) => {
                        const checked = item.userEnabled
                        return (
                          <article
                            key={item.id}
                            className="flex flex-col gap-4 px-4 py-4 md:flex-row md:items-start md:justify-between"
                          >
                            <div className="min-w-0 flex-1">
                              <div className="flex min-w-0 flex-wrap items-center gap-2">
                                <h3 className="truncate text-[15px] font-semibold text-zinc-950">
                                  {item.displayName || item.id}
                                </h3>
                                {!checked ? (
                                  <Badge variant="muted" size="sm">
                                    Off
                                  </Badge>
                                ) : null}
                                {!item.enabledByDefault ? (
                                  <Badge variant="outline" size="sm" className="border-zinc-200">
                                    Optional
                                  </Badge>
                                ) : null}
                              </div>
                              <p className="mt-2 line-clamp-2 max-w-[84ch] text-sm leading-6 text-zinc-600">
                                {getSkillSummary(item)}
                              </p>
                              <dl className="mt-3 grid gap-x-4 gap-y-1 text-[12px] leading-5 text-zinc-500 sm:grid-cols-[88px_minmax(0,1fr)]">
                                <dt className="font-medium text-zinc-400">Trigger</dt>
                                <dd className="min-w-0 text-zinc-600">
                                  {item.whenToUse || 'No trigger guidance provided.'}
                                </dd>
                                <dt className="font-medium text-zinc-400">Tools</dt>
                                <dd className="min-w-0 truncate text-zinc-600">
                                  {getToolSummary(item)}
                                </dd>
                              </dl>
                            </div>

                            <div className="flex shrink-0 items-center justify-between gap-3 md:justify-end">
                              <span className="text-sm text-zinc-500">
                                {checked ? 'Enabled' : 'Disabled'}
                              </span>
                              <Switch
                                checked={checked}
                                disabled={savePrefs.isPending || !item.enabledByDefault}
                                onCheckedChange={(on) => toggleSkill(item.id, on)}
                                aria-label={`Toggle ${item.id}`}
                              />
                            </div>
                          </article>
                        )
                      })}
                    </div>
                  </section>
                ))}
          </section>

          {!loading && filteredItems.length === 0 ? (
            <div className="mt-10 rounded-lg border border-zinc-200 bg-white p-8 text-center">
              <p className="text-sm font-medium text-zinc-900">No skills found</p>
              <p className="mt-1 text-sm text-zinc-500">
                Try a different domain, status, or search term.
              </p>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  )
}
