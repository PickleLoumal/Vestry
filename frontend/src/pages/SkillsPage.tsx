import { SETTINGS_PAGES } from '@/components/layout/settingsNavigation'
import { SettingsPage } from '@/components/settings/SettingsPage'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import { Card } from '@/components/ui/Card'
import { VestryFilterPill } from '@/components/ui/VestryFilterPill'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { SOFT_CARD_SURFACE_CLASS } from '@/components/ui/cardSurface'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { customFetch } from '@/shared/api'
import { File01Icon, Folder01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { queryOptions, useQuery } from '@tanstack/react-query'
import { X } from '@/components/icons/AppIcons'
import { useEffect, useMemo, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

type SkillCatalogItem = {
  id: string
  displayName: string
  description: string
  whenToUse: string
  bodyMarkdown: string
  sourceFiles: string[]
  domain: string
  allowedTools: string[]
}

type SkillCatalogResponse = { items: SkillCatalogItem[] }

type SkillSourceFileResponse = {
  skillId: string
  fileName: string
  markdown: string
}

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
}

type SkillWithDomain = {
  item: SkillCatalogItem
  domain: SkillDomain
}

const SKILL_SKELETON_KEYS = [
  'skill-skeleton-a',
  'skill-skeleton-b',
  'skill-skeleton-c',
  'skill-skeleton-d',
  'skill-skeleton-e',
  'skill-skeleton-f',
]

const EMPTY_SOURCE_FILES: string[] = []
const FRONTEND_HIDDEN_SKILL_IDS = new Set(['dream-profile'])

const GENERAL_DOMAIN: SkillDomain = { id: 'general', label: 'General', description: '' }
const DOMAIN_DEFINITIONS: SkillDomain[] = [
  { id: 'psychology', label: 'Psychology', description: '' },
  { id: 'personal_finance', label: 'Personal finance', description: '' },
  { id: 'finance', label: 'Finance', description: '' },
  { id: 'investing', label: 'Investing', description: '' },
  { id: 'markets', label: 'Markets & data', description: '' },
  { id: 'travel', label: 'Travel', description: '' },
  { id: 'reasoning', label: 'Reasoning', description: '' },
]

function mapCatalogItem(raw: Record<string, unknown>): SkillCatalogItem {
  const tools = raw.allowed_tools
  const sourceFiles = raw.source_files
  return {
    id: String(raw.id ?? ''),
    displayName: String(raw.display_name ?? ''),
    domain: String(raw.domain ?? 'general'),
    description: String(raw.description ?? ''),
    whenToUse: String(raw.when_to_use ?? ''),
    bodyMarkdown: String(raw.body_markdown ?? ''),
    sourceFiles: Array.isArray(sourceFiles) ? sourceFiles.map((file) => String(file)) : [],
    allowedTools: Array.isArray(tools) ? tools.map((t) => String(t)) : [],
  }
}

async function fetchCatalog(): Promise<SkillCatalogResponse> {
  const raw = await customFetch<{ items: Record<string, unknown>[] }>('/agents/skills/catalog', {
    method: 'GET',
  })
  return { items: raw.items.map(mapCatalogItem) }
}

async function fetchSkillSourceFile(
  skillId: string,
  fileName: string
): Promise<SkillSourceFileResponse> {
  const raw = await customFetch<Record<string, unknown>>(
    `/agents/skills/${encodeURIComponent(skillId)}/source-files/${encodeSourceFilePath(fileName)}`,
    { method: 'GET' }
  )
  return {
    skillId: String(raw.skill_id ?? skillId),
    fileName: String(raw.file_name ?? fileName),
    markdown: String(raw.markdown ?? ''),
  }
}

function encodeSourceFilePath(fileName: string): string {
  return fileName.split('/').map(encodeURIComponent).join('/')
}

function getSkillSummary(item: SkillCatalogItem): string {
  return item.description || item.whenToUse || 'No description provided.'
}

function getSearchText(item: SkillCatalogItem): string {
  return [item.id, item.displayName, item.description, item.whenToUse].join(' ').toLowerCase()
}

function getSkillDomain(item: SkillCatalogItem): SkillDomain {
  return DOMAIN_DEFINITIONS.find((domain) => domain.id === item.domain) ?? GENERAL_DOMAIN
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

interface SkillCardProps {
  entry: SkillWithDomain
  onPreview: (entry: SkillWithDomain) => void
}

function SkillCard({ entry, onPreview }: SkillCardProps) {
  const { item } = entry
  const title = item.displayName || item.id

  return (
    <Card
      className={cn(
        SOFT_CARD_SURFACE_CLASS,
        'flex flex-col transition-colors hover:bg-surface-soft/60 md:flex-row md:items-start md:justify-between'
      )}
    >
      <button
        type="button"
        className="min-w-0 flex-1 px-4 py-4 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
        onClick={() => onPreview(entry)}
        aria-label={`Preview ${title}`}
      >
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h3 className="truncate text-[15px] font-semibold text-foreground">{title}</h3>
        </div>
        <p className="mt-2 line-clamp-2 max-w-[84ch] text-sm leading-6 text-secondary-text">
          {getSkillSummary(item)}
        </p>
      </button>
    </Card>
  )
}

function SkillPreviewMarkdown({ content }: { content: string }) {
  return (
    <div className="max-w-none text-sm leading-6 text-strong">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ children }) => (
            <h1 className="mb-4 border-b border-border-soft pb-3 text-[18px] font-semibold leading-7 text-foreground first:mt-0">
              {children}
            </h1>
          ),
          h2: ({ children }) => (
            <h2 className="mb-3 mt-6 text-[15px] font-semibold leading-6 text-foreground first:mt-0">
              {children}
            </h2>
          ),
          h3: ({ children }) => (
            <h3 className="mb-2 mt-5 text-sm font-semibold leading-6 text-foreground first:mt-0">
              {children}
            </h3>
          ),
          h4: ({ children }) => (
            <h4 className="mb-2 mt-4 text-[13px] font-semibold leading-5 text-foreground first:mt-0">
              {children}
            </h4>
          ),
          p: ({ children }) => <p className="mb-3 leading-6 last:mb-0">{children}</p>,
          strong: ({ children }) => (
            <strong className="font-semibold text-foreground">{children}</strong>
          ),
          em: ({ children }) => <em className="text-strong">{children}</em>,
          ul: ({ children }) => (
            <ul className="my-3 list-outside list-disc space-y-1.5 pl-5 marker:text-subtle">
              {children}
            </ul>
          ),
          ol: ({ children }) => (
            <ol className="my-3 list-outside list-decimal space-y-2 pl-5 marker:text-muted-foreground">
              {children}
            </ol>
          ),
          li: ({ children }) => (
            <li className="pl-1 leading-6 text-strong [&>ol]:mb-1 [&>ol]:mt-1.5 [&>p]:mb-1 [&>p:last-child]:mb-0 [&>ul]:mb-1 [&>ul]:mt-1.5">
              {children}
            </li>
          ),
          a: ({ href, children }) => (
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              className="font-medium text-blue-ink underline decoration-blue-ink/25 underline-offset-2 hover:decoration-blue-ink/60"
            >
              {children}
            </a>
          ),
          code: ({ className, children }) => {
            const codeText = Array.isArray(children) ? children.join('') : String(children ?? '')
            const isBlock = Boolean(className) || codeText.includes('\n')
            return (
              <code
                className={cn(
                  isBlock
                    ? 'block whitespace-pre font-mono text-[12px] leading-5 text-strong'
                    : 'rounded-md bg-muted px-1.5 py-0.5 font-mono text-[12px] text-strong'
                )}
              >
                {children}
              </code>
            )
          },
          pre: ({ children }) => (
            <pre className="my-4 overflow-x-auto rounded-xl border border-border bg-surface-soft p-3">
              {children}
            </pre>
          ),
          blockquote: ({ children }) => (
            <blockquote className="my-4 border-l border-border pl-4 text-secondary-text">
              {children}
            </blockquote>
          ),
          hr: () => <div className="my-6 border-t border-border-soft" />,
          table: ({ children }) => (
            <div className="my-4 overflow-x-auto rounded-xl border border-border">
              <table className="w-full min-w-[36rem] table-fixed text-left">{children}</table>
            </div>
          ),
          thead: ({ children }) => (
            <thead className="bg-surface-soft text-muted-foreground">{children}</thead>
          ),
          tr: ({ children }) => (
            <tr className="border-b border-border-soft last:border-b-0">{children}</tr>
          ),
          th: ({ children }) => (
            <th className="px-3 py-2 text-[12px] font-semibold leading-5 text-secondary-text">
              {children}
            </th>
          ),
          td: ({ children }) => (
            <td className="px-3 py-2 align-top text-[12px] leading-5 text-strong">{children}</td>
          ),
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  )
}

function getDefaultSourceFile(sourceFiles: string[], bodyMarkdown: string): string {
  if (sourceFiles.includes('SKILL.md')) return 'SKILL.md'
  if (sourceFiles.length > 0) return sourceFiles[0]
  return bodyMarkdown.trim() ? 'SKILL.md' : ''
}

type SourceFileTreeEntry =
  | { kind: 'folder'; key: string; name: string; depth: number }
  | { kind: 'file'; key: string; name: string; path: string; depth: number }

function buildSourceFileTreeEntries(sourceFiles: string[]): SourceFileTreeEntry[] {
  const entries: SourceFileTreeEntry[] = []
  const seenFolders = new Set<string>()

  for (const file of sourceFiles) {
    const parts = file.split('/').filter(Boolean)
    if (parts.length === 0) continue

    let folderPath = ''
    for (let index = 0; index < parts.length - 1; index += 1) {
      const name = parts[index]
      folderPath = folderPath ? `${folderPath}/${name}` : name
      if (seenFolders.has(folderPath)) continue
      seenFolders.add(folderPath)
      entries.push({ kind: 'folder', key: `folder:${folderPath}`, name, depth: index })
    }

    entries.push({
      kind: 'file',
      key: `file:${file}`,
      name: parts[parts.length - 1],
      path: file,
      depth: parts.length - 1,
    })
  }

  return entries
}

function SkillSourceFileTree({
  selectedFile,
  sourceFiles,
  onSelect,
}: {
  selectedFile: string
  sourceFiles: string[]
  onSelect: (file: string) => void
}) {
  if (sourceFiles.length === 0) return null
  const entries = buildSourceFileTreeEntries(sourceFiles)

  return (
    <div className="mt-3 space-y-1.5">
      {entries.map((entry) => {
        const paddingLeft = 12 + entry.depth * 14

        if (entry.kind === 'folder') {
          return (
            <div
              key={entry.key}
              className="flex h-8 w-full items-center gap-2 px-3 text-left text-[12px] font-semibold text-muted-foreground"
              style={{ paddingLeft }}
            >
              <HugeiconsIcon
                icon={Folder01Icon}
                className="size-4 text-muted-foreground"
                strokeWidth={1.7}
              />
              <span className="truncate">{entry.name}</span>
            </div>
          )
        }

        return (
          <button
            type="button"
            key={entry.key}
            className={cn(
              'flex h-9 w-full items-center gap-2 rounded-lg pr-3 text-left text-[13px] font-semibold text-strong transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong',
              selectedFile === entry.path ? 'bg-muted' : 'bg-transparent'
            )}
            style={{ paddingLeft }}
            onClick={() => onSelect(entry.path)}
            aria-current={selectedFile === entry.path ? 'page' : undefined}
            title={entry.path}
          >
            <HugeiconsIcon
              icon={File01Icon}
              className="size-4 shrink-0 text-secondary-text"
              strokeWidth={1.7}
            />
            <span className="truncate">{entry.name}</span>
          </button>
        )
      })}
    </div>
  )
}

function SkillPreviewBody({
  body,
  fileLoadError,
  isLoading,
  item,
}: {
  body: string
  fileLoadError: string | null
  isLoading: boolean
  item: SkillCatalogItem
}) {
  if (isLoading) {
    return (
      <div className="space-y-3">
        <Skeleton className="h-5 w-48" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-5/6" />
      </div>
    )
  }

  if (fileLoadError) {
    return <p className="text-sm text-red-ink">{fileLoadError}</p>
  }

  if (body) {
    return <SkillPreviewMarkdown content={body} />
  }

  return (
    <div className="grid gap-5">
      <section>
        <h3 className="text-[12px] font-semibold uppercase text-subtle">When to use</h3>
        <p className="mt-2 text-sm leading-6 text-strong">
          {item.whenToUse || 'No trigger guidance provided.'}
        </p>
      </section>

      <section>
        <h3 className="text-[12px] font-semibold uppercase text-subtle">Tools</h3>
        {item.allowedTools.length > 0 ? (
          <div className="mt-2 flex flex-wrap gap-2">
            {item.allowedTools.map((tool) => (
              <span
                key={tool}
                className="rounded-full border border-border bg-background px-2.5 py-1 text-[12px] text-strong"
              >
                {tool}
              </span>
            ))}
          </div>
        ) : (
          <p className="mt-2 text-sm leading-6 text-strong">No dedicated tools</p>
        )}
      </section>
    </div>
  )
}

interface SkillPreviewDialogProps {
  entry: SkillWithDomain | null
  open: boolean
  onOpenChange: (open: boolean) => void
}

function SkillPreviewDialog({ entry, open, onOpenChange }: SkillPreviewDialogProps) {
  const item = entry?.item ?? null
  const sourceFiles = item?.sourceFiles ?? EMPTY_SOURCE_FILES
  const [selectedFile, setSelectedFile] = useState('SKILL.md')

  useEffect(() => {
    if (!item) return
    setSelectedFile(getDefaultSourceFile(sourceFiles, item.bodyMarkdown))
  }, [item, sourceFiles])

  const selectedFileIsRealSource = item ? sourceFiles.includes(selectedFile) : false
  const selectedFileHasCatalogBody =
    selectedFile === 'SKILL.md' && Boolean(item?.bodyMarkdown.trim())
  const shouldFetchSourceFile = Boolean(
    item && selectedFile && selectedFileIsRealSource && !selectedFileHasCatalogBody
  )

  const sourceFileQuery = useQuery({
    queryKey: ['skills', item?.id, 'source-file', selectedFile],
    queryFn: () => fetchSkillSourceFile(item?.id ?? '', selectedFile),
    enabled: shouldFetchSourceFile,
  })

  if (!entry) {
    return <Dialog open={open} onOpenChange={onOpenChange} />
  }

  const currentItem = entry.item
  const title = currentItem.displayName || currentItem.id
  const about = currentItem.description || 'No description provided.'
  const loadedMarkdown = sourceFileQuery.data?.markdown.trim() ?? ''
  const body = selectedFileHasCatalogBody ? currentItem.bodyMarkdown.trim() : loadedMarkdown
  const fileLoadError =
    shouldFetchSourceFile && sourceFileQuery.isError
      ? sourceFileQuery.error instanceof Error
        ? sourceFileQuery.error.message
        : 'Failed to load source file.'
      : null

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="h-[clamp(560px,82vh,900px)] max-h-[calc(100vh-48px)] w-[clamp(720px,76vw,1440px)] max-w-[calc(100vw-48px)] gap-0 overflow-hidden rounded-[10px] border-0 bg-background p-0 shadow-[0_24px_80px_rgba(15,23,42,calc(0.22*var(--shadow-strength)))]">
        <DialogTitle className="sr-only">{title} preview</DialogTitle>
        <DialogDescription className="sr-only">Skill details and configuration.</DialogDescription>

        <div className="flex h-full min-h-0 flex-col overflow-hidden bg-surface-soft">
          <header className="flex min-h-14 shrink-0 items-center justify-between border-b border-border/80 bg-surface-soft px-5 py-3">
            <h2 className="truncate text-[15px] font-semibold leading-6 text-strong">
              {currentItem.id}
            </h2>
            <DialogClose className="flex size-8 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong">
              <X className="size-4" strokeWidth={1.7} />
              <span className="sr-only">Close</span>
            </DialogClose>
          </header>

          <div className="grid min-h-0 flex-1 grid-cols-[250px_minmax(0,1fr)]">
            <aside className="min-h-0 overflow-y-auto border-r border-border/80 bg-surface-soft px-4 py-4">
              <section className="border-b border-border/80 pb-4">
                <div className="flex w-full items-center text-left text-[12px] font-semibold text-muted-foreground">
                  About
                </div>
                <p className="mt-3 text-[13px] font-medium leading-5 text-strong">{about}</p>
              </section>

              <section className="mt-4">
                <div className="flex w-full items-center text-left text-[12px] font-semibold text-muted-foreground">
                  Files
                </div>
                <SkillSourceFileTree
                  selectedFile={selectedFile}
                  sourceFiles={sourceFiles}
                  onSelect={setSelectedFile}
                />
              </section>
            </aside>

            <main className="min-h-0 overflow-y-auto bg-surface-soft">
              <div className="mx-auto w-full max-w-[1480px] px-10 py-5 lg:px-14">
                <section className="border-b border-t border-border/70 py-6 text-[14px] leading-7 text-strong">
                  <p>
                    <span className="font-semibold text-foreground">name:</span> {currentItem.id}
                  </p>
                  <p>
                    <span className="font-semibold text-foreground">description:</span> {about}
                  </p>
                </section>

                <div className="py-6">
                  <SkillPreviewBody
                    body={body}
                    fileLoadError={fileLoadError}
                    isLoading={sourceFileQuery.isLoading}
                    item={currentItem}
                  />
                </div>
              </div>
            </main>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}

export function skillsCatalogQueryOptions() {
  return queryOptions({ queryKey: ['skills', 'catalog'], queryFn: fetchCatalog })
}

export function SkillsPage() {
  const [searchQuery, setSearchQuery] = useState('')
  const [activeDomain, setActiveDomain] = useState<SkillDomainId>('all')
  const [previewingSkillId, setPreviewingSkillId] = useState<string | null>(null)

  const catalogQuery = useQuery(skillsCatalogQueryOptions())
  const error = catalogQuery.error instanceof Error ? catalogQuery.error.message : null

  const skillsWithDomains = useMemo(
    () =>
      (catalogQuery.data?.items ?? [])
        .filter((item) => !FRONTEND_HIDDEN_SKILL_IDS.has(item.id))
        .map((item) => ({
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
      if (!q) return true
      return [getSearchText(item), domain.label.toLowerCase()].join(' ').includes(q)
    })
  }, [activeDomain, searchQuery, skillsWithDomains])

  const groupedItems = useMemo(() => groupByDomain(filteredItems), [filteredItems])
  const previewingSkill = useMemo(
    () => skillsWithDomains.find(({ item }) => item.id === previewingSkillId) ?? null,
    [previewingSkillId, skillsWithDomains]
  )

  const loading = catalogQuery.isLoading

  return (
    <SettingsPage title={SETTINGS_PAGES.skills.text}>
      <VestrySearchInput
        label="Search skills"
        placeholder="Search skills"
        value={searchQuery}
        onChange={(event) => setSearchQuery(event.target.value)}
        onClear={() => setSearchQuery('')}
      />
      {error ? (
        <div
          className="mt-6 rounded-lg border border-red-edge bg-red-soft px-4 py-3 text-sm text-red-ink"
          role="alert"
        >
          {error}
        </div>
      ) : null}

      <section className="mt-6" aria-label="Skill filters">
        <fieldset className="m-0 flex flex-wrap gap-2 border-0 p-0" aria-label="Skill domains">
          {domainOptions.map((domain) => {
            const selected = activeDomain === domain.id
            return (
              <VestryFilterPill
                key={domain.id}
                label={domain.label}
                count={domain.count}
                selected={selected}
                onClick={() => setActiveDomain(domain.id)}
              />
            )
          })}
        </fieldset>
      </section>

      <section className="mt-8 space-y-8">
        {loading
          ? SKILL_SKELETON_KEYS.map((key) => (
              <Skeleton key={key} className="h-[132px] rounded-lg border border-border" />
            ))
          : groupedItems.map(({ domain, items }) => (
              <section key={domain.id} aria-labelledby={`skill-domain-${domain.id}`}>
                <div className="mb-3">
                  <SettingsSectionTitle id={`skill-domain-${domain.id}`}>
                    {domain.label}
                  </SettingsSectionTitle>
                </div>

                <div className="grid gap-3">
                  {items.map((entry) => (
                    <SkillCard
                      key={entry.item.id}
                      entry={entry}
                      onPreview={(nextEntry) => setPreviewingSkillId(nextEntry.item.id)}
                    />
                  ))}
                </div>
              </section>
            ))}
      </section>

      {!loading && filteredItems.length === 0 ? (
        <Card className={cn(SOFT_CARD_SURFACE_CLASS, 'mt-10 p-8 text-center')}>
          <p className="text-sm font-medium text-foreground">No skills found</p>
          <p className="mt-1 text-sm text-muted-foreground">
            Try a different domain or search term.
          </p>
        </Card>
      ) : null}
      <SkillPreviewDialog
        entry={previewingSkill}
        open={previewingSkill !== null}
        onOpenChange={(open) => {
          if (!open) setPreviewingSkillId(null)
        }}
      />
    </SettingsPage>
  )
}
