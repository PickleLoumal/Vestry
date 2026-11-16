import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { ArrowDown01Icon, ArrowReloadHorizontalIcon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { cn } from '@/lib/utils'
import { ApiError, customFetch } from '@/shared/api'
import type { ToolResultMetadataEvidenceSourceOverride } from '@/shared/api/generated/model'
import {
  Alert02Icon,
  CheckmarkCircle02Icon,
  CodeIcon,
  FileBracesIcon,
  FilterResetIcon,
  PlayIcon,
  Search01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { type KeyboardEvent, useEffect, useMemo, useState } from 'react'

type JsonObject = Record<string, unknown>

type MaterializedToolEvidence = {
  handle: JsonObject
  item: JsonObject
}

type JsonSchema = {
  type?: string | string[]
  properties?: Record<string, JsonSchema>
  required?: string[]
  default?: unknown
  enum?: unknown[]
  items?: JsonSchema
  description?: string
  minimum?: number
  maximum?: number
  additionalProperties?: unknown
}

type ToolResultMetadata = {
  outputSchema: JsonObject | null
  persistAboveChars: number | null
  neverPersist: boolean
  referenceKind: 'json_ref' | 'text_ref'
  fetchToolName: string | null
  emitsEvidence: boolean
  evidenceSourceOverride: ToolResultMetadataEvidenceSourceOverride | null
  defaultSummary: string
}

type ToolCatalogItem = {
  name: string
  aliases: string[]
  description: string
  inputSchema: JsonSchema
  group: string
  userFacingName: string
  capabilityKind: 'skill' | 'read' | 'search' | 'command' | 'analysis' | 'action'
  interactionKind: 'none' | 'question' | 'permission' | 'proposal'
  activitySurface: 'work' | 'interaction' | 'answer_body'
  resultSurface: 'work' | 'interaction' | 'answer_body'
  collapseKind: 'default' | 'search' | 'read' | 'list' | 'skill'
  resultKind: 'text' | 'metric' | 'table' | 'document' | 'artifact_ref' | 'approval'
  isNative: boolean
  isReadOnly: boolean
  isDestructive: boolean
  requiresUserInteraction: boolean
  toolRef: string
  namespace: string
  contractVersion: string
  schemaDigest: string
  exposure: 'direct' | 'searchable' | 'internal'
  readiness: 'ready' | 'partial' | 'unavailable'
  isExecutable: boolean
  disabledReason: string | null
  resultMetadata: ToolResultMetadata
}

type ToolCatalogResponse = {
  items: ToolCatalogItem[]
}

type ToolExecuteResponse = {
  toolName: string
  runId: string
  callId: string
  status: 'success' | 'error'
  durationMs: number
  summary: string
  output: unknown
  display: JsonObject | null
  evidence: MaterializedToolEvidence[]
  proof: {
    status: 'available' | 'missing' | 'not_required'
    attempts: number
    lastErrorType: string | null
  }
  attributionToken: string
}

type StatusFilter = 'all' | 'read_only' | 'native' | 'searchable' | 'proposal'
type InspectorTab = 'payload' | 'schema' | 'contract'

const STATUS_FILTERS: { id: StatusFilter; label: string }[] = [
  { id: 'all', label: 'All states' },
  { id: 'read_only', label: 'Read-only' },
  { id: 'native', label: 'Native' },
  { id: 'searchable', label: 'Searchable' },
  { id: 'proposal', label: 'Proposal' },
]

const WIRE = {
  activitySurface: 'activity_surface',
  attributionToken: 'attribution_token',
  callId: 'call_id',
  capabilityKind: 'capability_kind',
  collapseKind: 'collapse_kind',
  contractVersion: 'contract_version',
  defaultSummary: 'default_summary',
  disabledReason: 'disabled_reason',
  durationMs: 'duration_ms',
  emitsEvidence: 'emits_evidence',
  evidenceSourceOverride: 'evidence_source_override',
  exposure: 'exposure',
  fetchToolName: 'fetch_tool_name',
  inputSchema: 'input_schema',
  interactionKind: 'interaction_kind',
  isDestructive: 'is_destructive',
  isExecutable: 'is_executable',
  isNative: 'is_native',
  isReadOnly: 'is_read_only',
  namespace: 'namespace',
  neverPersist: 'never_persist',
  outputSchema: 'output_schema',
  persistAboveChars: 'persist_above_chars',
  readiness: 'readiness',
  referenceKind: 'reference_kind',
  requiresUserInteraction: 'requires_user_interaction',
  resultKind: 'result_kind',
  resultMetadata: 'result_metadata',
  resultSurface: 'result_surface',
  runId: 'run_id',
  lastErrorType: 'last_error_type',
  schemaDigest: 'schema_digest',
  toolName: 'tool_name',
  toolRef: 'tool_ref',
  userFacingName: 'user_facing_name',
} as const

function stringify(value: unknown): string {
  return JSON.stringify(value, null, 2)
}

function humanizeToken(value: string): string {
  return value.replaceAll('_', ' ').replace(/^\w/, (character) => character.toUpperCase())
}

function schemaType(schema: JsonSchema | undefined): string {
  const type = schema?.type
  if (Array.isArray(type)) return type.join(' | ')
  return type || 'any'
}

function emptyValueForSchema(schema: JsonSchema | undefined): unknown {
  if (!schema) return undefined
  if ('default' in schema) return schema.default
  const type = schemaType(schema)
  if (type === 'array') return []
  if (type === 'object') return {}
  if (type === 'boolean') return false
  return undefined
}

export function buildDefaultArguments(schema: JsonSchema | undefined): JsonObject {
  const properties = schema?.properties ?? {}
  const result: JsonObject = {}
  for (const [name, property] of Object.entries(properties)) {
    if ('default' in property) {
      result[name] = property.default
    }
  }
  return result
}

export function missingRequiredArguments(
  schema: JsonSchema | undefined,
  args: JsonObject
): string[] {
  const required = schema?.required ?? []
  return required.filter((name) => {
    const value = args[name]
    if (value == null) return true
    if (typeof value === 'string') return value.trim() === ''
    if (Array.isArray(value)) return value.length === 0
    return false
  })
}

function stringArray(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)) : []
}

function isJsonObject(value: unknown): value is JsonObject {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function isMaterializedToolEvidence(value: unknown): value is MaterializedToolEvidence {
  return isJsonObject(value) && isJsonObject(value.handle) && isJsonObject(value.item)
}

function mapResultMetadata(raw: Record<string, unknown>): ToolResultMetadata {
  const persistAboveValue = raw[WIRE.persistAboveChars]
  const fetchToolNameValue = raw[WIRE.fetchToolName]
  const evidenceSourceOverrideValue = raw[WIRE.evidenceSourceOverride]
  const defaultSummaryValue = raw[WIRE.defaultSummary]
  return {
    outputSchema: (raw[WIRE.outputSchema] as JsonObject | null | undefined) ?? null,
    persistAboveChars: typeof persistAboveValue === 'number' ? persistAboveValue : null,
    neverPersist: Boolean(raw[WIRE.neverPersist]),
    referenceKind: raw[WIRE.referenceKind] === 'text_ref' ? 'text_ref' : 'json_ref',
    fetchToolName: typeof fetchToolNameValue === 'string' ? fetchToolNameValue : null,
    emitsEvidence: Boolean(raw[WIRE.emitsEvidence]),
    evidenceSourceOverride:
      typeof evidenceSourceOverrideValue === 'string'
        ? (evidenceSourceOverrideValue as ToolResultMetadata['evidenceSourceOverride'])
        : null,
    defaultSummary: typeof defaultSummaryValue === 'string' ? defaultSummaryValue : '',
  }
}

function mapCatalogItem(raw: Record<string, unknown>): ToolCatalogItem {
  const disabledReasonValue = raw[WIRE.disabledReason]
  const metadata =
    raw[WIRE.resultMetadata] && typeof raw[WIRE.resultMetadata] === 'object'
      ? (raw[WIRE.resultMetadata] as Record<string, unknown>)
      : {}
  return {
    name: String(raw.name ?? ''),
    aliases: stringArray(raw.aliases),
    description: String(raw.description ?? ''),
    inputSchema:
      raw[WIRE.inputSchema] && typeof raw[WIRE.inputSchema] === 'object'
        ? (raw[WIRE.inputSchema] as JsonSchema)
        : { type: 'object', properties: {} },
    group: String(raw.group ?? 'custom'),
    userFacingName: String(raw[WIRE.userFacingName] ?? raw.name ?? ''),
    capabilityKind: raw[WIRE.capabilityKind] as ToolCatalogItem['capabilityKind'],
    interactionKind: raw[WIRE.interactionKind] as ToolCatalogItem['interactionKind'],
    activitySurface: raw[WIRE.activitySurface] as ToolCatalogItem['activitySurface'],
    resultSurface: raw[WIRE.resultSurface] as ToolCatalogItem['resultSurface'],
    collapseKind: raw[WIRE.collapseKind] as ToolCatalogItem['collapseKind'],
    resultKind: raw[WIRE.resultKind] as ToolCatalogItem['resultKind'],
    isNative: Boolean(raw[WIRE.isNative]),
    isReadOnly: Boolean(raw[WIRE.isReadOnly]),
    isDestructive: Boolean(raw[WIRE.isDestructive]),
    requiresUserInteraction: Boolean(raw[WIRE.requiresUserInteraction]),
    toolRef: String(raw[WIRE.toolRef]),
    namespace: String(raw[WIRE.namespace]),
    contractVersion: String(raw[WIRE.contractVersion]),
    schemaDigest: String(raw[WIRE.schemaDigest]),
    exposure: raw[WIRE.exposure] as ToolCatalogItem['exposure'],
    readiness: raw[WIRE.readiness] as ToolCatalogItem['readiness'],
    isExecutable: Boolean(raw[WIRE.isExecutable]),
    disabledReason: typeof disabledReasonValue === 'string' ? disabledReasonValue : null,
    resultMetadata: mapResultMetadata(metadata),
  }
}

function mapExecuteResponse(raw: Record<string, unknown>): ToolExecuteResponse {
  const rawProof = isJsonObject(raw.proof) ? raw.proof : {}
  const proofStatus = rawProof.status
  const lastErrorType = rawProof[WIRE.lastErrorType]
  return {
    toolName: String(raw[WIRE.toolName] ?? ''),
    runId: String(raw[WIRE.runId] ?? ''),
    callId: String(raw[WIRE.callId] ?? ''),
    status: raw.status === 'error' ? 'error' : 'success',
    durationMs: Number(raw[WIRE.durationMs] ?? 0),
    summary: String(raw.summary ?? ''),
    output: raw.output,
    display: raw.display && typeof raw.display === 'object' ? (raw.display as JsonObject) : null,
    evidence: Array.isArray(raw.evidence) ? raw.evidence.filter(isMaterializedToolEvidence) : [],
    proof: {
      status:
        proofStatus === 'available' || proofStatus === 'missing' ? proofStatus : 'not_required',
      attempts: Number(rawProof.attempts ?? 0),
      lastErrorType:
        typeof lastErrorType === 'string' ? lastErrorType : null,
    },
    attributionToken: String(raw[WIRE.attributionToken] ?? ''),
  }
}

async function fetchToolCatalog(): Promise<ToolCatalogResponse> {
  const raw = await customFetch<{ items: Record<string, unknown>[] }>('/agents/tools/catalog', {
    method: 'GET',
  })
  return { items: raw.items.map(mapCatalogItem) }
}

async function executeTool(body: {
  toolName: string
  arguments: JsonObject
  attributionToken: string | null
}): Promise<ToolExecuteResponse> {
  const raw = await customFetch<Record<string, unknown>>('/agents/tools/execute', {
    method: 'POST',
    body: {
      [WIRE.toolName]: body.toolName,
      arguments: body.arguments,
      ...(body.attributionToken ? { [WIRE.attributionToken]: body.attributionToken } : {}),
    },
  })
  return mapExecuteResponse(raw)
}

function matchesStatusFilter(tool: ToolCatalogItem, filter: StatusFilter): boolean {
  if (filter === 'read_only') return tool.isReadOnly
  if (filter === 'native') return tool.isNative
  if (filter === 'searchable') return tool.exposure === 'searchable'
  if (filter === 'proposal') return tool.interactionKind === 'proposal'
  return true
}

function ToolBadge({
  children,
  tone = 'zinc',
}: {
  children: string
  tone?: 'zinc' | 'green' | 'amber' | 'red'
}) {
  const className =
    tone === 'green'
      ? 'bg-emerald-soft text-emerald-ink shadow-[inset_0_0_0_1px_rgba(5,150,105,0.14)]'
      : tone === 'amber'
        ? 'bg-amber-soft text-amber-ink shadow-[inset_0_0_0_1px_rgba(217,119,6,0.16)]'
        : tone === 'red'
          ? 'bg-red-soft text-red-ink shadow-[inset_0_0_0_1px_rgba(220,38,38,0.14)]'
          : 'bg-muted text-secondary-text shadow-[inset_0_0_0_1px_rgba(24,24,27,0.05)]'
  return (
    <span
      className={cn(
        'inline-flex h-5 items-center rounded-full px-2 text-[11px] font-medium',
        className
      )}
    >
      {children}
    </span>
  )
}

const FIELD_CONTROL_CLASS =
  'h-9 rounded-lg border-0 bg-surface-soft text-[13px] shadow-[inset_0_0_0_1px_rgba(24,24,27,0.09)] outline-none transition-[background-color,box-shadow] focus-visible:ring-2 focus-visible:ring-border-strong focus-visible:ring-offset-0'

function SchemaField({
  name,
  schema,
  value,
  required,
  onChange,
}: {
  name: string
  schema: JsonSchema
  value: unknown
  required: boolean
  onChange: (value: unknown) => void
}) {
  const type = schemaType(schema)
  const enumValues = schema.enum ?? []
  const description = schema.description?.trim()
  const fieldId = `tool-arg-${name.replace(/[^A-Za-z0-9_-]/g, '-')}`

  return (
    <div className="grid gap-3 border-t border-border-soft py-4 first:border-t-0 lg:grid-cols-[minmax(0,0.88fr)_minmax(220px,1.12fr)] lg:gap-6">
      <div className="min-w-0 pt-0.5">
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor={fieldId} className="font-mono text-[12px] font-medium text-foreground">
            {name}
          </label>
          <ToolBadge tone={required ? 'amber' : 'zinc'}>{required ? 'Required' : type}</ToolBadge>
        </div>
        {description ? (
          <p className="mt-1.5 text-xs leading-5 text-muted-foreground">{description}</p>
        ) : null}
      </div>

      <div className="min-w-0">
        {enumValues.length > 0 ? (
          <div className="relative">
            <select
              id={fieldId}
              value={value == null ? '' : String(value)}
              onChange={(event) => onChange(event.target.value || undefined)}
              className={cn(FIELD_CONTROL_CLASS, 'w-full appearance-none px-3 pr-9')}
            >
              <option value="">Select value</option>
              {enumValues.map((option) => (
                <option key={String(option)} value={String(option)}>
                  {String(option)}
                </option>
              ))}
            </select>
            <HugeiconsIcon
              icon={ArrowDown01Icon}
              size={14}
              strokeWidth={1.7}
              className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-subtle"
              aria-hidden
            />
          </div>
        ) : type === 'boolean' ? (
          <label
            htmlFor={fieldId}
            className={cn(
              FIELD_CONTROL_CLASS,
              'flex w-full cursor-pointer items-center justify-between px-3'
            )}
          >
            <span className="text-secondary-text">{value ? 'Enabled' : 'Disabled'}</span>
            <input
              id={fieldId}
              type="checkbox"
              checked={Boolean(value)}
              onChange={(event) => onChange(event.target.checked)}
              className="size-4 rounded border-border-strong accent-selection-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-selection-accent/25"
            />
          </label>
        ) : type === 'number' || type === 'integer' ? (
          <Input
            id={fieldId}
            type="number"
            value={typeof value === 'number' ? String(value) : ''}
            min={schema.minimum}
            max={schema.maximum}
            onChange={(event) => {
              const next = event.target.value
              onChange(next === '' ? undefined : Number(next))
            }}
            className={cn(FIELD_CONTROL_CLASS, 'w-full px-3')}
          />
        ) : type === 'array' || type === 'object' ? (
          <textarea
            id={fieldId}
            value={stringify(value ?? emptyValueForSchema(schema))}
            onChange={(event) => {
              try {
                onChange(JSON.parse(event.target.value))
              } catch {
                // Keep the canonical JSON editor as the validation source.
              }
            }}
            className="h-28 w-full resize-y rounded-lg border-0 bg-surface-soft px-3 py-2.5 font-mono text-xs leading-5 text-strong shadow-[inset_0_0_0_1px_rgba(24,24,27,0.09)] outline-none transition-shadow focus-visible:ring-2 focus-visible:ring-border-strong"
          />
        ) : (
          <Input
            id={fieldId}
            value={typeof value === 'string' ? value : ''}
            onChange={(event) => onChange(event.target.value || undefined)}
            className={cn(FIELD_CONTROL_CLASS, 'w-full px-3')}
          />
        )}
      </div>
    </div>
  )
}

function JsonBlock({ value, className }: { value: unknown; className?: string }) {
  return (
    <pre
      className={cn(
        'max-h-[460px] overflow-auto rounded-xl bg-[#181817] p-4 font-mono text-[11px] leading-5 text-zinc-200 shadow-[inset_0_0_0_1px_rgba(255,255,255,0.06)]',
        className
      )}
    >
      {stringify(value)}
    </pre>
  )
}

function InspectorTabButton({
  active,
  children,
  onClick,
}: {
  active: boolean
  children: string
  onClick: () => void
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={cn(
        'relative h-8 px-2 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong',
        active ? 'text-foreground' : 'text-subtle hover:text-strong'
      )}
    >
      {children}
      <span
        className={cn(
          'absolute inset-x-2 bottom-0 h-px bg-inverse transition-opacity',
          active ? 'opacity-100' : 'opacity-0'
        )}
        aria-hidden
      />
    </button>
  )
}

export function ToolPlaygroundPage() {
  const [searchQuery, setSearchQuery] = useState('')
  const [groupFilter, setGroupFilter] = useState('all')
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [executableOnly, setExecutableOnly] = useState(false)
  const [selectedName, setSelectedName] = useState<string | null>(null)
  const [argumentsObject, setArgumentsObject] = useState<JsonObject>({})
  const [jsonText, setJsonText] = useState('{}')
  const [jsonError, setJsonError] = useState<string | null>(null)
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('payload')
  const [attributionToken, setAttributionToken] = useState<string | null>(null)

  const catalogQuery = useQuery({
    queryKey: ['tools', 'catalog'],
    queryFn: fetchToolCatalog,
  })

  const executeMutation = useMutation({
    mutationFn: executeTool,
    onSuccess: (result) => setAttributionToken(result.attributionToken),
  })

  const allTools = catalogQuery.data?.items ?? []
  const groups = useMemo(
    () => ['all', ...Array.from(new Set(allTools.map((tool) => tool.group))).sort()],
    [allTools]
  )

  const filteredTools = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return allTools.filter((tool) => {
      if (groupFilter !== 'all' && tool.group !== groupFilter) return false
      if (executableOnly && !tool.isExecutable) return false
      if (!matchesStatusFilter(tool, statusFilter)) return false
      if (!q) return true
      const haystack = [
        tool.name,
        tool.userFacingName,
        tool.description,
        tool.group,
        ...tool.aliases,
      ]
        .join(' ')
        .toLowerCase()
      return haystack.includes(q)
    })
  }, [allTools, executableOnly, groupFilter, searchQuery, statusFilter])

  const selectedTool =
    filteredTools.find((tool) => tool.name === selectedName) ?? filteredTools[0] ?? null

  // Reset the editor only when switching tools.
  // biome-ignore lint/correctness/useExhaustiveDependencies: mutation state reset is tied to selected tool identity
  useEffect(() => {
    if (!selectedTool) return
    if (selectedTool.name !== selectedName) {
      setSelectedName(selectedTool.name)
    }
    const defaults = buildDefaultArguments(selectedTool.inputSchema)
    setArgumentsObject(defaults)
    setJsonText(stringify(defaults))
    setJsonError(null)
    setInspectorTab('payload')
    executeMutation.reset()
  }, [selectedTool?.name])

  const toolsByGroup = useMemo(() => {
    const grouped = new Map<string, ToolCatalogItem[]>()
    for (const tool of filteredTools) {
      const bucket = grouped.get(tool.group) ?? []
      bucket.push(tool)
      grouped.set(tool.group, bucket)
    }
    return Array.from(grouped.entries()).sort(([a], [b]) => a.localeCompare(b))
  }, [filteredTools])

  const requiredMissing = missingRequiredArguments(selectedTool?.inputSchema, argumentsObject)
  const parameterEntries = Object.entries(selectedTool?.inputSchema.properties ?? {})
  const canExecute =
    Boolean(selectedTool?.isExecutable) && !jsonError && requiredMissing.length === 0
  const executableCount = allTools.filter((tool) => tool.isExecutable).length
  const hasActiveFilters =
    searchQuery.trim().length > 0 ||
    groupFilter !== 'all' ||
    statusFilter !== 'all' ||
    executableOnly

  const updateArguments = (next: JsonObject) => {
    setArgumentsObject(next)
    setJsonText(stringify(next))
    setJsonError(null)
  }

  const updateField = (name: string, value: unknown) => {
    const next = { ...argumentsObject }
    if (value === undefined) {
      delete next[name]
    } else {
      next[name] = value
    }
    updateArguments(next)
  }

  const handleJsonChange = (value: string) => {
    setJsonText(value)
    try {
      const parsed = JSON.parse(value)
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        setJsonError('Arguments must be a JSON object.')
        return
      }
      setArgumentsObject(parsed as JsonObject)
      setJsonError(null)
    } catch (error) {
      setJsonError(error instanceof Error ? error.message : 'Invalid JSON.')
    }
  }

  const handleExecute = () => {
    if (!selectedTool || !canExecute) return
    executeMutation.mutate({
      toolName: selectedTool.name,
      arguments: argumentsObject,
      attributionToken,
    })
  }

  const handleWorkspaceKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (!(event.metaKey || event.ctrlKey) || event.key !== 'Enter') return
    event.preventDefault()
    if (!executeMutation.isPending) handleExecute()
  }

  const resetFilters = () => {
    setSearchQuery('')
    setGroupFilter('all')
    setStatusFilter('all')
    setExecutableOnly(false)
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background font-sans text-foreground">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Tools', icon: CodeIcon }]} />

      <main
        className="min-h-0 flex-1 overflow-y-auto px-5 pb-16 pt-8 lg:px-8 lg:pt-10"
        onKeyDown={handleWorkspaceKeyDown}
      >
        <div className="mx-auto w-full max-w-[1580px]">
          <header className="mb-7 flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
            <div>
              <h1 className="text-2xl font-medium tracking-[-0.035em] text-foreground">
                Tool playground
              </h1>
              <p className="mt-2 text-sm leading-6 text-muted-foreground">
                Inspect registered capabilities, shape arguments, and run safe local tools against
                the active ledger context.
              </p>
            </div>
            <dl className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-muted-foreground">
              <div className="flex items-baseline gap-1.5">
                <dd className="font-mono text-[13px] font-medium tabular-nums text-foreground">
                  {allTools.length}
                </dd>
                <dt>registered</dt>
              </div>
              <div className="h-3 w-px bg-surface-pressed" aria-hidden />
              <div className="flex items-baseline gap-1.5">
                <dd className="font-mono text-[13px] font-medium tabular-nums text-foreground">
                  {executableCount}
                </dd>
                <dt>executable</dt>
              </div>
              <div className="h-3 w-px bg-surface-pressed" aria-hidden />
              <div className="flex items-baseline gap-1.5">
                <dd className="font-mono text-[13px] font-medium tabular-nums text-foreground">
                  {groups.length - 1}
                </dd>
                <dt>groups</dt>
              </div>
            </dl>
          </header>

          <section className="grid min-h-[760px] overflow-hidden rounded-[18px] bg-background shadow-[0_0_0_1px_rgba(24,24,27,calc(0.10*var(--shadow-strength))),0_18px_50px_rgba(24,24,27,calc(0.04*var(--shadow-strength)))] xl:grid-cols-[280px_minmax(390px,1fr)_330px] 2xl:grid-cols-[310px_minmax(480px,1fr)_370px]">
            <aside className="min-w-0 border-b border-border bg-surface-soft/40 xl:border-b-0 xl:border-r">
              <div className="border-b border-border p-4">
                <div className="mb-3 flex items-center justify-between gap-3">
                  <div>
                    <h2 className="text-sm font-medium text-foreground">Tool catalog</h2>
                    <p className="mt-0.5 text-xs text-subtle">
                      {filteredTools.length} of {allTools.length} shown
                    </p>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    aria-label="Reset filters"
                    title="Reset filters"
                    disabled={!hasActiveFilters}
                    onClick={resetFilters}
                    className="text-subtle hover:text-strong"
                  >
                    <HugeiconsIcon icon={FilterResetIcon} size={14} strokeWidth={1.7} aria-hidden />
                  </Button>
                </div>

                <div className="relative">
                  <HugeiconsIcon
                    icon={Search01Icon}
                    size={15}
                    strokeWidth={1.7}
                    className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-subtle"
                    aria-hidden
                  />
                  <Input
                    aria-label="Search tools"
                    value={searchQuery}
                    onChange={(event) => setSearchQuery(event.target.value)}
                    placeholder="Search tools"
                    className={cn(FIELD_CONTROL_CLASS, 'w-full pl-9 pr-3')}
                  />
                </div>

                <div className="mt-2 grid grid-cols-2 gap-2">
                  <div className="relative">
                    <select
                      aria-label="Filter by tool group"
                      value={groupFilter}
                      onChange={(event) => setGroupFilter(event.target.value)}
                      className={cn(
                        FIELD_CONTROL_CLASS,
                        'w-full appearance-none px-2.5 pr-8 text-xs'
                      )}
                    >
                      {groups.map((group) => (
                        <option key={group} value={group}>
                          {group === 'all' ? 'All groups' : humanizeToken(group)}
                        </option>
                      ))}
                    </select>
                    <HugeiconsIcon
                      icon={ArrowDown01Icon}
                      size={13}
                      strokeWidth={1.7}
                      className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-subtle"
                      aria-hidden
                    />
                  </div>
                  <div className="relative">
                    <select
                      aria-label="Filter by tool state"
                      value={statusFilter}
                      onChange={(event) => setStatusFilter(event.target.value as StatusFilter)}
                      className={cn(
                        FIELD_CONTROL_CLASS,
                        'w-full appearance-none px-2.5 pr-8 text-xs'
                      )}
                    >
                      {STATUS_FILTERS.map((filter) => (
                        <option key={filter.id} value={filter.id}>
                          {filter.label}
                        </option>
                      ))}
                    </select>
                    <HugeiconsIcon
                      icon={ArrowDown01Icon}
                      size={13}
                      strokeWidth={1.7}
                      className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-subtle"
                      aria-hidden
                    />
                  </div>
                </div>

                <label className="mt-3 flex min-h-7 cursor-pointer items-center gap-2 text-xs text-secondary-text">
                  <input
                    type="checkbox"
                    checked={executableOnly}
                    onChange={(event) => setExecutableOnly(event.target.checked)}
                    className="size-3.5 rounded border-border-strong accent-selection-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-selection-accent/25"
                  />
                  Executable only
                </label>
              </div>

              <div className="max-h-[720px] overflow-y-auto px-2 py-3">
                {catalogQuery.isLoading ? (
                  <div className="space-y-2 px-2 py-3" aria-label="Loading tool catalog">
                    {[0, 1, 2, 3, 4].map((index) => (
                      <div key={index} className="animate-pulse rounded-[10px] px-2 py-2.5">
                        <div className="h-3 w-3/4 rounded bg-surface-pressed" />
                        <div className="mt-2 h-2.5 w-1/2 rounded bg-muted" />
                      </div>
                    ))}
                  </div>
                ) : catalogQuery.isError ? (
                  <div className="px-4 py-10 text-center">
                    <p className="text-sm font-medium text-strong">Catalog unavailable</p>
                    <p className="mt-1 text-xs leading-5 text-subtle">
                      The registered tool list could not be loaded.
                    </p>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="mt-4"
                      onClick={() => void catalogQuery.refetch()}
                    >
                      <HugeiconsIcon
                        icon={ArrowReloadHorizontalIcon}
                        size={13}
                        strokeWidth={1.7}
                        aria-hidden
                      />
                      Try again
                    </Button>
                  </div>
                ) : toolsByGroup.length === 0 ? (
                  <div className="px-4 py-12 text-center">
                    <p className="text-sm font-medium text-strong">No matching tools</p>
                    <p className="mt-1 text-xs leading-5 text-subtle">
                      Adjust the catalog filters to widen the result set.
                    </p>
                  </div>
                ) : (
                  toolsByGroup.map(([group, tools]) => (
                    <div key={group} className="mb-5 last:mb-0">
                      <div className="flex items-center justify-between px-2 pb-1.5 text-[11px] font-medium text-subtle">
                        <span>{humanizeToken(group)}</span>
                        <span className="font-mono tabular-nums">{tools.length}</span>
                      </div>
                      <div className="space-y-0.5">
                        {tools.map((tool) => {
                          const active = selectedTool?.name === tool.name
                          return (
                            <button
                              key={tool.name}
                              type="button"
                              aria-current={active ? 'true' : undefined}
                              onClick={() => setSelectedName(tool.name)}
                              className={cn(
                                'group w-full rounded-[10px] px-2.5 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-selection-accent/20',
                                active
                                  ? 'bg-selection-accent/[0.06] text-foreground'
                                  : 'text-strong hover:bg-muted/80'
                              )}
                            >
                              <div className="flex min-w-0 items-center gap-2">
                                <span
                                  className={cn(
                                    'size-1.5 shrink-0 rounded-full',
                                    active && tool.isExecutable ? 'bg-emerald-500' : 'bg-surface-strong'
                                  )}
                                  data-tool-status-marker
                                  aria-hidden
                                />
                                <span className="truncate font-mono text-[12px] font-medium">
                                  {tool.name}
                                </span>
                              </div>
                              <div className="mt-1 truncate pl-3.5 text-[11px] text-subtle transition-colors group-hover:text-muted-foreground">
                                {tool.userFacingName}
                              </div>
                            </button>
                          )
                        })}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </aside>

            <section className="min-w-0 border-b border-border bg-background xl:border-b-0 xl:border-r">
              {selectedTool ? (
                <div className="p-5 sm:p-6 2xl:p-7">
                  <header>
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="break-all font-mono text-lg font-medium tracking-[-0.025em] text-foreground">
                        {selectedTool.name}
                      </h2>
                      <ToolBadge tone={selectedTool.isExecutable ? 'green' : 'zinc'}>
                        {selectedTool.isExecutable ? 'executable' : 'docs only'}
                      </ToolBadge>
                      {selectedTool.isNative ? <ToolBadge>native</ToolBadge> : null}
                      {selectedTool.exposure !== 'direct' ? (
                        <ToolBadge tone={selectedTool.exposure === 'searchable' ? 'amber' : 'zinc'}>
                          {selectedTool.exposure}
                        </ToolBadge>
                      ) : null}
                      {selectedTool.readiness !== 'ready' ? (
                        <ToolBadge
                          tone={selectedTool.readiness === 'unavailable' ? 'red' : 'amber'}
                        >
                          {selectedTool.readiness}
                        </ToolBadge>
                      ) : null}
                    </div>
                    <p className="mt-1.5 text-xs font-medium text-subtle">
                      {selectedTool.userFacingName}
                    </p>
                    <p className="mt-4 max-w-3xl text-sm leading-6 text-secondary-text">
                      {selectedTool.description || 'No description provided.'}
                    </p>
                  </header>

                  {!selectedTool.isExecutable && selectedTool.disabledReason ? (
                    <div
                      role="note"
                      className="mt-5 flex items-start gap-2.5 rounded-[10px] bg-amber-soft px-3.5 py-3 text-xs leading-5 text-amber-ink shadow-[inset_0_0_0_1px_rgba(217,119,6,0.14)]"
                    >
                      <HugeiconsIcon
                        icon={Alert02Icon}
                        size={15}
                        strokeWidth={1.7}
                        className="mt-0.5 shrink-0"
                        aria-hidden
                      />
                      <span>{selectedTool.disabledReason}</span>
                    </div>
                  ) : null}

                  <dl className="mt-6 grid grid-cols-2 border-y border-border-soft sm:grid-cols-4 sm:divide-x sm:divide-border-soft">
                    {[
                      ['Group', selectedTool.group],
                      ['Collapse', selectedTool.collapseKind],
                      ['Result', selectedTool.resultKind],
                      ['Reference', selectedTool.resultMetadata.referenceKind],
                    ].map(([label, value]) => (
                      <div key={label} className="min-w-0 px-3 py-3 first:pl-0 sm:last:pr-0">
                        <dt className="text-[11px] text-subtle">{label}</dt>
                        <dd className="mt-1 truncate font-mono text-[11px] font-medium text-strong">
                          {value}
                        </dd>
                      </div>
                    ))}
                  </dl>

                  <section className="mt-7" aria-labelledby="tool-arguments-title">
                    <div className="flex items-end justify-between gap-4 border-b border-border-soft pb-3">
                      <div>
                        <div className="flex items-center gap-2">
                          <HugeiconsIcon
                            icon={FileBracesIcon}
                            size={15}
                            strokeWidth={1.7}
                            className="text-muted-foreground"
                            aria-hidden
                          />
                          <h3
                            id="tool-arguments-title"
                            className="text-sm font-medium text-foreground"
                          >
                            Arguments
                          </h3>
                        </div>
                        <p className="mt-1 text-xs text-subtle">
                          {parameterEntries.length} parameters ·{' '}
                          {(selectedTool.inputSchema.required ?? []).length} required
                        </p>
                      </div>
                    </div>

                    {parameterEntries.length === 0 ? (
                      <div className="flex min-h-28 items-center justify-center border-b border-border-soft text-center">
                        <p className="text-sm text-subtle">No input parameters declared.</p>
                      </div>
                    ) : (
                      <div>
                        {parameterEntries.map(([name, schema]) => (
                          <SchemaField
                            key={name}
                            name={name}
                            schema={schema}
                            value={argumentsObject[name]}
                            required={(selectedTool.inputSchema.required ?? []).includes(name)}
                            onChange={(value) => updateField(name, value)}
                          />
                        ))}
                      </div>
                    )}

                    <div className="mt-4 flex flex-col gap-3 border-t border-border-soft pt-4 sm:flex-row sm:items-center sm:justify-between">
                      <div className="min-w-0 text-xs leading-5">
                        {jsonError ? (
                          <span className="text-red-ink">Fix the payload JSON before running.</span>
                        ) : requiredMissing.length > 0 ? (
                          <span className="text-amber-ink">
                            Missing required: {requiredMissing.join(', ')}
                          </span>
                        ) : selectedTool.isExecutable ? (
                          <span className="text-subtle">
                            {selectedTool.isReadOnly
                              ? 'Read-only execution in the current context.'
                              : 'Executable in the current context.'}
                          </span>
                        ) : (
                          <span className="text-subtle">Contract inspection only.</span>
                        )}
                      </div>
                      <Button
                        type="button"
                        onClick={handleExecute}
                        disabled={!canExecute || executeMutation.isPending}
                        className="min-w-24 shrink-0 gap-2"
                      >
                        {executeMutation.isPending ? (
                          <span
                            className="size-1.5 animate-pulse rounded-full bg-current"
                            aria-hidden
                          />
                        ) : (
                          <HugeiconsIcon icon={PlayIcon} size={14} strokeWidth={1.9} aria-hidden />
                        )}
                        Run
                        <span
                          className="ml-1 hidden text-[10px] font-normal text-white/55 sm:inline"
                          aria-hidden
                        >
                          ⌘↵
                        </span>
                      </Button>
                    </div>
                  </section>

                  {executeMutation.data || executeMutation.error ? (
                    <section
                      className="mt-8 border-t border-border pt-6"
                      aria-labelledby="execution-result-title"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <div className="flex items-center gap-2">
                            <HugeiconsIcon
                              icon={CheckmarkCircle02Icon}
                              size={15}
                              strokeWidth={1.7}
                              className={
                                executeMutation.data?.status === 'success'
                                  ? 'text-emerald-ink'
                                  : 'text-red-ink'
                              }
                              aria-hidden
                            />
                            <h3
                              id="execution-result-title"
                              className="text-sm font-medium text-foreground"
                            >
                              Execution result
                            </h3>
                          </div>
                          {executeMutation.data ? (
                            <div className="mt-2">
                              <p className="text-sm leading-6 text-secondary-text">
                                {executeMutation.data.summary}
                              </p>
                              <p className="mt-1 break-all font-mono text-[10px] leading-4 text-subtle">
                                run {executeMutation.data.runId} · call{' '}
                                {executeMutation.data.callId}
                              </p>
                            </div>
                          ) : null}
                        </div>
                        {executeMutation.data ? (
                          <div className="flex items-center gap-2">
                            <ToolBadge
                              tone={executeMutation.data.status === 'success' ? 'green' : 'red'}
                            >
                              {executeMutation.data.status}
                            </ToolBadge>
                            <ToolBadge
                              tone={
                                executeMutation.data.proof.status === 'available'
                                  ? 'green'
                                  : executeMutation.data.proof.status === 'missing'
                                    ? 'amber'
                                    : 'zinc'
                              }
                            >
                              {executeMutation.data.proof.status === 'available'
                                ? 'proof available'
                                : executeMutation.data.proof.status === 'missing'
                                  ? 'proof missing'
                                  : 'proof not required'}
                            </ToolBadge>
                            <span className="font-mono text-[11px] tabular-nums text-subtle">
                              {executeMutation.data.durationMs} ms
                            </span>
                          </div>
                        ) : null}
                      </div>

                      {executeMutation.error ? (
                        <div
                          role="alert"
                          className="mt-4 rounded-[10px] bg-red-soft px-3.5 py-3 text-sm text-red-ink shadow-[inset_0_0_0_1px_rgba(220,38,38,0.14)]"
                        >
                          {executeMutation.error instanceof ApiError
                            ? executeMutation.error.message
                            : 'Tool execution failed.'}
                        </div>
                      ) : null}

                      {executeMutation.data ? (
                        <div className="mt-5 space-y-5">
                          {executeMutation.data.proof.status === 'missing' ? (
                            <div
                              role="alert"
                              className="rounded-[10px] bg-amber-soft px-3.5 py-3 text-sm text-amber-ink shadow-[inset_0_0_0_1px_rgba(217,119,6,0.16)]"
                            >
                              Evidence was generated, but its source proof was not persisted
                              {executeMutation.data.proof.lastErrorType
                                ? ` (${executeMutation.data.proof.lastErrorType})`
                                : ''}
                              .
                            </div>
                          ) : null}
                          <div>
                            <h4 className="mb-2 text-xs font-medium text-muted-foreground">Output</h4>
                            <JsonBlock value={executeMutation.data.output} />
                          </div>
                          {executeMutation.data.evidence.length > 0 ? (
                            <div>
                              <h4 className="mb-2 text-xs font-medium text-muted-foreground">Evidence</h4>
                              <JsonBlock value={executeMutation.data.evidence} />
                            </div>
                          ) : null}
                          {executeMutation.data.display ? (
                            <div>
                              <h4 className="mb-2 text-xs font-medium text-muted-foreground">
                                Display contract
                              </h4>
                              <JsonBlock value={executeMutation.data.display} />
                            </div>
                          ) : null}
                        </div>
                      ) : null}
                    </section>
                  ) : null}
                </div>
              ) : (
                <div className="flex min-h-[520px] items-center justify-center px-8 text-center">
                  <div>
                    <HugeiconsIcon
                      icon={CodeIcon}
                      size={22}
                      strokeWidth={1.4}
                      className="mx-auto text-disabled"
                      aria-hidden
                    />
                    <p className="mt-3 text-sm font-medium text-strong">No tool selected</p>
                    <p className="mt-1 text-xs text-subtle">
                      Choose a catalog entry or reset the active filters.
                    </p>
                  </div>
                </div>
              )}
            </section>

            <aside className="min-w-0 bg-surface-soft/40">
              {selectedTool ? (
                <div className="p-4 2xl:p-5">
                  <div className="flex items-center justify-between gap-3 border-b border-border">
                    <h2 className="text-sm font-medium text-foreground">Contract inspector</h2>
                    <div
                      className="flex items-center gap-1"
                      role="tablist"
                      aria-label="Contract inspector"
                    >
                      <InspectorTabButton
                        active={inspectorTab === 'payload'}
                        onClick={() => setInspectorTab('payload')}
                      >
                        Payload
                      </InspectorTabButton>
                      <InspectorTabButton
                        active={inspectorTab === 'schema'}
                        onClick={() => setInspectorTab('schema')}
                      >
                        Schema
                      </InspectorTabButton>
                      <InspectorTabButton
                        active={inspectorTab === 'contract'}
                        onClick={() => setInspectorTab('contract')}
                      >
                        Result
                      </InspectorTabButton>
                    </div>
                  </div>

                  {inspectorTab === 'payload' ? (
                    <div className="pt-4" role="tabpanel">
                      <label
                        htmlFor="tool-arguments-json"
                        className="mb-2 block text-xs font-medium text-muted-foreground"
                      >
                        Arguments JSON
                      </label>
                      <textarea
                        id="tool-arguments-json"
                        spellCheck={false}
                        value={jsonText}
                        onChange={(event) => handleJsonChange(event.target.value)}
                        className={cn(
                          'h-[360px] w-full resize-y rounded-xl border-0 bg-[#181817] p-4 font-mono text-[11px] leading-5 text-zinc-200 shadow-[inset_0_0_0_1px_rgba(255,255,255,0.06)] outline-none transition-shadow placeholder:text-zinc-400 focus-visible:ring-2',
                          jsonError ? 'ring-2 ring-red-edge/50' : 'focus-visible:ring-subtle'
                        )}
                      />
                      {jsonError ? (
                        <p className="mt-2 text-xs leading-5 text-red-ink">{jsonError}</p>
                      ) : requiredMissing.length > 0 ? (
                        <p className="mt-2 text-xs leading-5 text-amber-ink">
                          Missing required: {requiredMissing.join(', ')}
                        </p>
                      ) : (
                        <p className="mt-2 text-xs leading-5 text-subtle">
                          Changes here stay synchronized with the form.
                        </p>
                      )}
                    </div>
                  ) : null}

                  {inspectorTab === 'schema' ? (
                    <div className="pt-4" role="tabpanel">
                      <p className="mb-2 text-xs font-medium text-muted-foreground">Input schema</p>
                      <JsonBlock value={selectedTool.inputSchema} className="max-h-[640px]" />
                    </div>
                  ) : null}

                  {inspectorTab === 'contract' ? (
                    <div className="pt-4" role="tabpanel">
                      <dl className="divide-y divide-border-soft border-y border-border-soft">
                        {[
                          ['Reference', selectedTool.resultMetadata.referenceKind],
                          [
                            'Persist above',
                            selectedTool.resultMetadata.persistAboveChars == null
                              ? 'Not configured'
                              : `${selectedTool.resultMetadata.persistAboveChars} chars`,
                          ],
                          [
                            'Emits evidence',
                            selectedTool.resultMetadata.emitsEvidence ? 'Yes' : 'No',
                          ],
                          [
                            'Evidence source',
                            selectedTool.resultMetadata.evidenceSourceOverride ?? 'Tool-defined',
                          ],
                          [
                            'Never persists',
                            selectedTool.resultMetadata.neverPersist ? 'Yes' : 'No',
                          ],
                          ['Fetch tool', selectedTool.resultMetadata.fetchToolName ?? 'None'],
                        ].map(([label, value]) => (
                          <div key={label} className="flex items-start justify-between gap-4 py-3">
                            <dt className="text-xs text-subtle">{label}</dt>
                            <dd className="max-w-[58%] break-words text-right font-mono text-[11px] leading-5 text-strong">
                              {value}
                            </dd>
                          </div>
                        ))}
                      </dl>
                      <div className="mt-5">
                        <p className="mb-2 text-xs font-medium text-muted-foreground">Output schema</p>
                        {selectedTool.resultMetadata.outputSchema ? (
                          <JsonBlock value={selectedTool.resultMetadata.outputSchema} />
                        ) : (
                          <div className="flex min-h-24 items-center justify-center border-y border-border-soft text-xs text-subtle">
                            No output schema declared.
                          </div>
                        )}
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </aside>
          </section>
        </div>
      </main>
    </div>
  )
}
