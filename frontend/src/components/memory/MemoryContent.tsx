import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { WikiSource } from '@/shared/api/generated/model'

type RecordValue = Record<string, any>
const valueText = (value: any): string =>
  value == null ? '' : typeof value === 'object' ? valueText(value.value) : String(value)
const cell = (value: any) => valueText(value).replaceAll('|', '\\|').replaceAll('\n', ' ')
const table = (rows: RecordValue[]) => {
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row)))]
  return rows.length
    ? [
        `| ${columns.join(' | ')} |`,
        `| ${columns.map(() => '---').join(' | ')} |`,
        ...rows.map((row) => `| ${columns.map((key) => cell(row[key])).join(' | ')} |`),
      ].join('\n')
    : ''
}

function toolContent(output: any): string {
  if (typeof output === 'string') {
    try {
      return toolContent(JSON.parse(output))
    } catch {
      return output
    }
  }
  if (!output || typeof output !== 'object') return valueText(output)
  const rows = (output.items ?? []).flatMap((item: RecordValue) => {
    const fields = item.record?.fields ?? []
    if (!fields.length) return []
    return [
      Object.fromEntries([
        ...fields.map((field: RecordValue) => [field.label ?? field.field_id, valueText(field)]),
        ...['category', 'account_name', 'transaction_type']
          .filter((key) => item[key])
          .map((key) => [key.replaceAll('_', ' '), item[key]]),
      ]),
    ]
  })
  const values = (output.values ?? [])
    .filter((item: RecordValue) => item.label && item.value != null)
    .map((item: RecordValue) => ({ Item: item.label, Value: valueText(item) }))
  const scope = output.scope
  return [
    output.summary_text ?? output.summary ?? '',
    scope?.start_date && scope?.end_date ? `${scope.start_date} – ${scope.end_date}` : '',
    output.matched_count ? `Matching transactions: ${valueText(output.matched_count)}` : '',
    table(rows.length ? rows : values),
    output.pagination?.has_more
      ? 'This source contains one page of results. More transactions were available.'
      : '',
  ]
    .filter(Boolean)
    .join('\n\n')
}

/** Present source messages and record fields; transport and evidence metadata stay in the source. */
export function readableMemory(
  content: string,
  path: string
): { title?: string; summary?: string; sources?: WikiSource[]; body: string } {
  if (path.endsWith('.jsonl')) {
    const parts = content.split('\n').flatMap((line) => {
      if (!line.trim()) return []
      try {
        const record = JSON.parse(line)
        const payload = record.payload ?? record
        if (payload.role) {
          const text =
            typeof payload.content === 'string'
              ? payload.content
              : (payload.content ?? []).map((part: RecordValue) => part.text ?? '').join('\n')
          return text ? [`### ${payload.role === 'user' ? 'You' : 'Vestry'}\n\n${text}`] : []
        }
        if (payload.type === 'function_call_output') {
          const text = toolContent(payload.output)
          return text ? [text] : []
        }
        return []
      } catch {
        return line.trimStart().startsWith('{') ? [] : [line]
      }
    })
    return {
      body: parts.join('\n\n') || 'Open the original conversation to view this source.',
    }
  }
  const frontmatter = content.match(/^---\s*\n([\s\S]*?)\n---\s*\n/)
  let title: string | undefined
  let summary: string | undefined
  let sources: WikiSource[] | undefined
  if (frontmatter) {
    try {
      ;({ title, summary, sources } = JSON.parse(frontmatter[1]))
    } catch {
      /* Plain Markdown is also supported. */
    }
  }
  const body = frontmatter ? content.slice(frontmatter[0].length) : content
  return { title, summary, sources, body }
}

export function MemoryContent({ content, path }: { content: string; path: string }) {
  const { body } = readableMemory(content, path)
  const linked = body.replace(
    /\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g,
    (_, id, label) =>
      `[${label ?? id.split('/').at(-1)?.replaceAll('-', ' ')}](/memory?topic=${encodeURIComponent(id)})`
  )
  return (
    <div
      aria-label="Memory content"
      className="prose prose-sm max-w-none break-words text-zinc-700 prose-headings:font-medium prose-headings:text-zinc-800 prose-p:leading-7 prose-table:block prose-table:overflow-x-auto"
    >
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{linked}</ReactMarkdown>
    </div>
  )
}
