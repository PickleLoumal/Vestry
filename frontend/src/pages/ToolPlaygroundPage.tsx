import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { cn } from '@/lib/utils'
import { ApiError, customFetch } from '@/shared/api'
import { useMutation, useQuery } from '@tanstack/react-query'
import {
  AlertTriangle,
  Braces,
  CheckCircle2,
  CircleDashed,
  FileJson,
  Play,
  Search,
} from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

type JsonObject = Record<string, unknown>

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
  maxResultChars: number
  persistAboveChars: number | null
  neverPersist: boolean
  referenceKind: 'json_ref' | 'text_ref'
  fetchToolName: string | null
  extractsFacts: boolean
  factSourceOverride: string | null
  defaultSummary: string
}

type ToolCatalogItem = {
  name: string
  aliases: string[]
  description: string
  inputSchema: JsonSchema
  group: string
  userFacingName: string
  collapseKind: string
  resultKind: string
  isNative: boolean
  isReadOnly: boolean
  isDestructive: boolean
  requiresUserInteraction: boolean
  shouldDefer: boolean
  alwaysLoad: boolean
  isExecutable: boolean
  disabledReason: string | null
  resultMetadata: ToolResultMetadata
}

type ToolCatalogResponse = {
  items: ToolCatalogItem[]
}

type ToolExecuteResponse = {
  toolName: string
  status: 'success' | 'error'
  durationMs: number
  summary: string
  output: unknown
  display: JsonObject | null
  facts: JsonObject[]
}

type StatusFilter = 'all' | 'read_only' | 'native' | 'deferred' | 'proposal'

const STATUS_FILTERS: { id: StatusFilter; label: string }[] = [
  { id: 'all', label: 'All states' },
  { id: 'read_only', label: 'Read-only' },
  { id: 'native', label: 'Native' },
  { id: 'deferred', label: 'Deferred' },
  { id: 'proposal', label: 'Proposal' },
]

const WIRE = {
  alwaysLoad: 'always_load',
  collapseKind: 'collapse_kind',
  defaultSummary: 'default_summary',
  disabledReason: 'disabled_reason',
  durationMs: 'duration_ms',
  extractsFacts: 'extracts_facts',
  factSourceOverride: 'fact_source_override',
  fetchToolName: 'fetch_tool_name',
  inputSchema: 'input_schema',
  isDestructive: 'is_destructive',
  isExecutable: 'is_executable',
  isNative: 'is_native',
  isReadOnly: 'is_read_only',
  maxResultChars: 'max_result_chars',
  neverPersist: 'never_persist',
  outputSchema: 'output_schema',
  persistAboveChars: 'persist_above_chars',
  referenceKind: 'reference_kind',
  requiresUserInteraction: 'requires_user_interaction',
  resultKind: 'result_kind',
  resultMetadata: 'result_metadata',
  shouldDefer: 'should_defer',
  toolName: 'tool_name',
  userFacingName: 'user_facing_name',
} as const

function stringify(value: unknown): string {
  return JSON.stringify(value, null, 2)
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

function mapResultMetadata(raw: Record<string, unknown>): ToolResultMetadata {
  const persistAboveValue = raw[WIRE.persistAboveChars]
  const fetchToolNameValue = raw[WIRE.fetchToolName]
  const factSourceOverrideValue = raw[WIRE.factSourceOverride]
  const defaultSummaryValue = raw[WIRE.defaultSummary]
  return {
    outputSchema: (raw[WIRE.outputSchema] as JsonObject | null | undefined) ?? null,
    maxResultChars: Number(raw[WIRE.maxResultChars] ?? 0),
    persistAboveChars: typeof persistAboveValue === 'number' ? persistAboveValue : null,
    neverPersist: Boolean(raw[WIRE.neverPersist]),
    referenceKind: raw[WIRE.referenceKind] === 'text_ref' ? 'text_ref' : 'json_ref',
    fetchToolName: typeof fetchToolNameValue === 'string' ? fetchToolNameValue : null,
    extractsFacts: Boolean(raw[WIRE.extractsFacts]),
    factSourceOverride:
      typeof factSourceOverrideValue === 'string' ? factSourceOverrideValue : null,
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
    collapseKind: String(raw[WIRE.collapseKind] ?? 'default'),
    resultKind: String(raw[WIRE.resultKind] ?? 'text'),
    isNative: Boolean(raw[WIRE.isNative]),
    isReadOnly: Boolean(raw[WIRE.isReadOnly]),
    isDestructive: Boolean(raw[WIRE.isDestructive]),
    requiresUserInteraction: Boolean(raw[WIRE.requiresUserInteraction]),
    shouldDefer: Boolean(raw[WIRE.shouldDefer]),
    alwaysLoad: Boolean(raw[WIRE.alwaysLoad]),
    isExecutable: Boolean(raw[WIRE.isExecutable]),
    disabledReason: typeof disabledReasonValue === 'string' ? disabledReasonValue : null,
    resultMetadata: mapResultMetadata(metadata),
  }
}

function mapExecuteResponse(raw: Record<string, unknown>): ToolExecuteResponse {
  return {
    toolName: String(raw[WIRE.toolName] ?? ''),
    status: raw.status === 'error' ? 'error' : 'success',
    durationMs: Number(raw[WIRE.durationMs] ?? 0),
    summary: String(raw.summary ?? ''),
    output: raw.output,
    display: raw.display && typeof raw.display === 'object' ? (raw.display as JsonObject) : null,
    facts: Array.isArray(raw.facts)
      ? raw.facts.filter((fact): fact is JsonObject => Boolean(fact) && typeof fact === 'object')
      : [],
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
}): Promise<ToolExecuteResponse> {
  const raw = await customFetch<Record<string, unknown>>('/agents/tools/execute', {
    method: 'POST',
    body: {
      [WIRE.toolName]: body.toolName,
      arguments: body.arguments,
    },
  })
  return mapExecuteResponse(raw)
}

function matchesStatusFilter(tool: ToolCatalogItem, filter: StatusFilter): boolean {
  if (filter === 'read_only') return tool.isReadOnly
  if (filter === 'native') return tool.isNative
  if (filter === 'deferred') return tool.shouldDefer
  if (filter === 'proposal') return tool.resultKind === 'approval' || tool.group === 'proposal'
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
      ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
      : tone === 'amber'
        ? 'border-amber-200 bg-amber-50 text-amber-700'
        : tone === 'red'
          ? 'border-red-200 bg-red-50 text-red-700'
          : 'border-zinc-200 bg-zinc-50 text-zinc-600'
  return (
    <span className={cn('rounded-full border px-2 py-0.5 text-[11px] font-medium', className)}>
      {children}
    </span>
  )
}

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
    <div className="block rounded-[10px] border border-zinc-200 bg-white p-3">
      <div className="flex min-w-0 items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor={fieldId} className="font-mono text-[12px] font-semibold text-zinc-900">
              {name}
            </label>
            <ToolBadge tone={required ? 'amber' : 'zinc'}>{required ? 'required' : type}</ToolBadge>
          </div>
          {description ? (
            <p className="mt-1 text-xs leading-5 text-zinc-500">{description}</p>
          ) : null}
        </div>
      </div>

      <div className="mt-3">
        {enumValues.length > 0 ? (
          <select
            id={fieldId}
            value={value == null ? '' : String(value)}
            onChange={(event) => onChange(event.target.value || undefined)}
            className="h-9 w-full rounded-md border border-zinc-200 bg-white px-3 text-sm outline-none focus:border-zinc-400"
          >
            <option value="">Select value</option>
            {enumValues.map((option) => (
              <option key={String(option)} value={String(option)}>
                {String(option)}
              </option>
            ))}
          </select>
        ) : type === 'boolean' ? (
          <input
            id={fieldId}
            type="checkbox"
            checked={Boolean(value)}
            onChange={(event) => onChange(event.target.checked)}
            className="size-4 rounded border-zinc-300"
          />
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
            className="h-28 w-full rounded-md border border-zinc-200 bg-zinc-950 px-3 py-2 font-mono text-xs leading-5 text-zinc-100 outline-none focus:border-zinc-400"
          />
        ) : (
          <Input
            id={fieldId}
            value={typeof value === 'string' ? value : ''}
            onChange={(event) => onChange(event.target.value || undefined)}
          />
        )}
      </div>
    </div>
  )
}

function JsonBlock({ value }: { value: unknown }) {
  return (
    <pre className="max-h-[420px] overflow-auto rounded-[10px] bg-zinc-950 p-4 text-xs leading-5 text-zinc-100">
      {stringify(value)}
    </pre>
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

  const catalogQuery = useQuery({
    queryKey: ['tools', 'catalog'],
    queryFn: fetchToolCatalog,
  })

  const executeMutation = useMutation({
    mutationFn: executeTool,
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
    allTools.find((tool) => tool.name === selectedName) ?? filteredTools[0] ?? allTools[0] ?? null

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
  const canExecute =
    Boolean(selectedTool?.isExecutable) && !jsonError && requiredMissing.length === 0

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
    })
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-[#f7f7f5] text-zinc-900">
      <main className="min-h-0 flex-1 overflow-y-auto px-6 pb-16 pt-8 lg:px-10">
        <div className="mx-auto flex max-w-[1500px] flex-col gap-6">
          <header className="flex flex-col gap-4 border-b border-zinc-200 pb-6 lg:flex-row lg:items-end lg:justify-between">
            <div className="max-w-3xl">
              <p className="text-[11px] uppercase tracking-[0.22em] text-zinc-400">Agent Runtime</p>
              <h1 className="mt-2 text-4xl font-semibold tracking-[-0.04em] text-zinc-950">
                Tool Playground
              </h1>
              <p className="mt-3 text-sm leading-6 text-zinc-500">
                Browse every registered runtime tool, inspect its arguments and result contract,
                then run read-only local tools against the current backend context.
              </p>
            </div>
            <div className="grid grid-cols-3 gap-2 text-center sm:min-w-[360px]">
              <div className="rounded-[10px] border border-zinc-200 bg-white px-3 py-2">
                <div className="text-xl font-semibold tabular-nums">{allTools.length}</div>
                <div className="text-[11px] text-zinc-400">tools</div>
              </div>
              <div className="rounded-[10px] border border-zinc-200 bg-white px-3 py-2">
                <div className="text-xl font-semibold tabular-nums">
                  {allTools.filter((tool) => tool.isExecutable).length}
                </div>
                <div className="text-[11px] text-zinc-400">executable</div>
              </div>
              <div className="rounded-[10px] border border-zinc-200 bg-white px-3 py-2">
                <div className="text-xl font-semibold tabular-nums">{groups.length - 1}</div>
                <div className="text-[11px] text-zinc-400">groups</div>
              </div>
            </div>
          </header>

          <section className="grid min-h-[720px] gap-5 xl:grid-cols-[390px,minmax(0,1fr)]">
            <aside className="min-h-0 rounded-[14px] border border-zinc-200 bg-white">
              <div className="space-y-3 border-b border-zinc-200 p-4">
                <div className="relative block">
                  <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-zinc-400" />
                  <Input
                    aria-label="Search tools"
                    value={searchQuery}
                    onChange={(event) => setSearchQuery(event.target.value)}
                    placeholder="Search tools, groups, aliases"
                    className="pl-9"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <select
                    value={groupFilter}
                    onChange={(event) => setGroupFilter(event.target.value)}
                    className="h-9 rounded-md border border-zinc-200 bg-white px-2 text-sm outline-none focus:border-zinc-400"
                  >
                    {groups.map((group) => (
                      <option key={group} value={group}>
                        {group === 'all' ? 'All groups' : group}
                      </option>
                    ))}
                  </select>
                  <select
                    value={statusFilter}
                    onChange={(event) => setStatusFilter(event.target.value as StatusFilter)}
                    className="h-9 rounded-md border border-zinc-200 bg-white px-2 text-sm outline-none focus:border-zinc-400"
                  >
                    {STATUS_FILTERS.map((filter) => (
                      <option key={filter.id} value={filter.id}>
                        {filter.label}
                      </option>
                    ))}
                  </select>
                </div>
                <label className="flex items-center gap-2 text-sm text-zinc-600">
                  <input
                    type="checkbox"
                    checked={executableOnly}
                    onChange={(event) => setExecutableOnly(event.target.checked)}
                    className="size-4 rounded border-zinc-300"
                  />
                  Executable only
                </label>
              </div>

              <div className="max-h-[620px] overflow-y-auto p-2">
                {catalogQuery.isLoading ? (
                  <div className="p-8 text-sm text-zinc-400">Loading tool catalog...</div>
                ) : toolsByGroup.length === 0 ? (
                  <div className="p-8 text-sm text-zinc-400">No tools match these filters.</div>
                ) : (
                  toolsByGroup.map(([group, tools]) => (
                    <div key={group} className="mb-4">
                      <div className="px-2 pb-2 text-[11px] uppercase tracking-[0.18em] text-zinc-400">
                        {group}
                      </div>
                      <div className="space-y-1">
                        {tools.map((tool) => {
                          const active = selectedTool?.name === tool.name
                          return (
                            <button
                              key={tool.name}
                              type="button"
                              onClick={() => setSelectedName(tool.name)}
                              className={cn(
                                'w-full rounded-[10px] px-3 py-2.5 text-left transition',
                                active
                                  ? 'bg-zinc-950 text-white'
                                  : 'text-zinc-700 hover:bg-zinc-100'
                              )}
                            >
                              <div className="flex min-w-0 items-center gap-2">
                                {tool.isExecutable ? (
                                  <CheckCircle2 className="size-3.5 shrink-0 text-emerald-500" />
                                ) : (
                                  <CircleDashed className="size-3.5 shrink-0 text-zinc-400" />
                                )}
                                <span className="truncate font-mono text-[12px]">{tool.name}</span>
                              </div>
                              <div
                                className={cn(
                                  'mt-1 truncate text-xs',
                                  active ? 'text-zinc-300' : 'text-zinc-400'
                                )}
                              >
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

            <section className="min-w-0 rounded-[14px] border border-zinc-200 bg-white">
              {selectedTool ? (
                <div className="grid min-h-full lg:grid-cols-[minmax(0,1fr),420px]">
                  <div className="min-w-0 border-b border-zinc-200 p-5 lg:border-b-0 lg:border-r">
                    <div className="flex flex-wrap items-start justify-between gap-4">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <h2 className="font-mono text-xl font-semibold tracking-[-0.03em]">
                            {selectedTool.name}
                          </h2>
                          <ToolBadge tone={selectedTool.isExecutable ? 'green' : 'zinc'}>
                            {selectedTool.isExecutable ? 'executable' : 'docs only'}
                          </ToolBadge>
                          {selectedTool.isNative ? <ToolBadge>native</ToolBadge> : null}
                          {selectedTool.shouldDefer ? (
                            <ToolBadge tone="amber">deferred</ToolBadge>
                          ) : null}
                        </div>
                        <p className="mt-3 max-w-3xl text-sm leading-6 text-zinc-600">
                          {selectedTool.description || 'No description provided.'}
                        </p>
                      </div>
                      <Button
                        type="button"
                        onClick={handleExecute}
                        disabled={!canExecute || executeMutation.isPending}
                        className="shrink-0 gap-2"
                      >
                        <Play className="size-4" />
                        {executeMutation.isPending ? 'Running' : 'Run'}
                      </Button>
                    </div>

                    {!selectedTool.isExecutable && selectedTool.disabledReason ? (
                      <div className="mt-5 flex items-start gap-3 rounded-[10px] border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
                        <AlertTriangle className="mt-0.5 size-4 shrink-0" />
                        <span>{selectedTool.disabledReason}</span>
                      </div>
                    ) : null}

                    <div className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                      {[
                        ['group', selectedTool.group],
                        ['collapse', selectedTool.collapseKind],
                        ['result', selectedTool.resultKind],
                        ['reference', selectedTool.resultMetadata.referenceKind],
                      ].map(([label, value]) => (
                        <div key={label} className="rounded-[10px] border border-zinc-200 p-3">
                          <div className="text-[11px] uppercase tracking-[0.16em] text-zinc-400">
                            {label}
                          </div>
                          <div className="mt-1 truncate font-mono text-xs text-zinc-800">
                            {value}
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="mt-7">
                      <div className="mb-3 flex items-center gap-2">
                        <Braces className="size-4 text-zinc-500" />
                        <h3 className="text-sm font-semibold text-zinc-900">Arguments</h3>
                      </div>
                      <div className="grid gap-3">
                        {Object.entries(selectedTool.inputSchema.properties ?? {}).length === 0 ? (
                          <div className="rounded-[10px] border border-zinc-200 bg-zinc-50 p-5 text-sm text-zinc-500">
                            This tool does not declare input parameters.
                          </div>
                        ) : (
                          Object.entries(selectedTool.inputSchema.properties ?? {}).map(
                            ([name, schema]) => (
                              <SchemaField
                                key={name}
                                name={name}
                                schema={schema}
                                value={argumentsObject[name]}
                                required={(selectedTool.inputSchema.required ?? []).includes(name)}
                                onChange={(value) => updateField(name, value)}
                              />
                            )
                          )
                        )}
                      </div>
                    </div>

                    {executeMutation.data || executeMutation.error ? (
                      <div className="mt-7">
                        <div className="mb-3 flex items-center gap-2">
                          <FileJson className="size-4 text-zinc-500" />
                          <h3 className="text-sm font-semibold text-zinc-900">Result</h3>
                        </div>
                        {executeMutation.error ? (
                          <div className="rounded-[10px] border border-red-200 bg-red-50 p-4 text-sm text-red-700">
                            {executeMutation.error instanceof ApiError
                              ? executeMutation.error.message
                              : 'Tool execution failed.'}
                          </div>
                        ) : null}
                        {executeMutation.data ? (
                          <div className="space-y-4">
                            <div className="rounded-[10px] border border-zinc-200 p-4">
                              <div className="flex flex-wrap items-center gap-2">
                                <ToolBadge
                                  tone={executeMutation.data.status === 'success' ? 'green' : 'red'}
                                >
                                  {executeMutation.data.status}
                                </ToolBadge>
                                <span className="text-sm text-zinc-600">
                                  {executeMutation.data.summary}
                                </span>
                                <span className="text-xs text-zinc-400">
                                  {executeMutation.data.durationMs}ms
                                </span>
                              </div>
                            </div>
                            {executeMutation.data.facts.length > 0 ? (
                              <div className="rounded-[10px] border border-zinc-200 p-4">
                                <div className="mb-2 text-[11px] uppercase tracking-[0.16em] text-zinc-400">
                                  Facts
                                </div>
                                <JsonBlock value={executeMutation.data.facts} />
                              </div>
                            ) : null}
                            <JsonBlock value={executeMutation.data.output} />
                          </div>
                        ) : null}
                      </div>
                    ) : null}
                  </div>

                  <aside className="min-w-0 space-y-5 p-5">
                    <div>
                      <div className="mb-2 text-[11px] uppercase tracking-[0.16em] text-zinc-400">
                        Arguments JSON
                      </div>
                      <textarea
                        value={jsonText}
                        onChange={(event) => handleJsonChange(event.target.value)}
                        className={cn(
                          'h-56 w-full rounded-[10px] border bg-zinc-950 p-4 font-mono text-xs leading-5 text-zinc-100 outline-none',
                          jsonError ? 'border-red-400' : 'border-zinc-800 focus:border-zinc-500'
                        )}
                      />
                      {jsonError ? <p className="mt-2 text-xs text-red-600">{jsonError}</p> : null}
                      {requiredMissing.length > 0 ? (
                        <p className="mt-2 text-xs text-amber-700">
                          Missing required: {requiredMissing.join(', ')}
                        </p>
                      ) : null}
                    </div>

                    <div>
                      <div className="mb-2 text-[11px] uppercase tracking-[0.16em] text-zinc-400">
                        Input Schema
                      </div>
                      <JsonBlock value={selectedTool.inputSchema} />
                    </div>

                    <div>
                      <div className="mb-2 text-[11px] uppercase tracking-[0.16em] text-zinc-400">
                        Result Metadata
                      </div>
                      <JsonBlock value={selectedTool.resultMetadata} />
                    </div>
                  </aside>
                </div>
              ) : (
                <div className="p-10 text-sm text-zinc-400">Select a tool to inspect.</div>
              )}
            </section>
          </section>
        </div>
      </main>
    </div>
  )
}
