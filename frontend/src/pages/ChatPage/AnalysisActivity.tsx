import { commandActivityLabel, CommandActivitySummary } from './CommandActivitySummary'
import { analysisExecutionStatus } from './chatStreamUtils'
import { vqlActivity } from './vqlActivity'
import { Shimmer } from '@/components/ai-elements/shimmer'
import { CodexAnalysisShell } from '@/components/codex/CodexAnalysisShell'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ChevronRightIcon } from '@/components/ui/Icons'
import { memo, useContext, useId, useState } from 'react'
import type { ReactNode } from 'react'
import { useChatScrollLayoutChange } from './ChatScrollLayoutContext'
import { ToolActivityHost, ToolResultDisclosure } from './ToolActivityHost'
import type { ToolActivityDetails } from './types'

const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
const rows = (value: unknown): Record<string, unknown>[] =>
  Array.isArray(value) ? value.map(record) : []
const text = (value: unknown): string =>
  typeof value === 'string' || typeof value === 'number' ? String(value) : ''

export function analysisActivityPresentation(details: ToolActivityDetails | null, timelineActive?: boolean, activityTitle?: string) {
  const input = record(details?.arguments)
  const output = record(details?.output)
  const recipes = rows(input.values)
  const formulaOnly = recipes.length > 0 && !text(input.cmd)
  const command = formulaOnly ? '' : text(input.cmd) || text(output.command)
  const recorded = analysisExecutionStatus(output, details?.status)
  const status = recorded === 'running' && timelineActive === false ? 'unknown' : recorded
  const verb =
    status === 'running'
      ? formulaOnly
        ? 'Calculating'
        : 'Running'
      : status === 'unknown' ? 'Result unavailable for' : status === 'cancelled'
        ? 'Stopped'
        : status === 'failed'
          ? 'Failed'
          : formulaOnly
            ? 'Calculated'
            : 'Ran'
  const name = formulaOnly
    ? recipes.map((value) => text(value.label) || text(value.key)).join(', ')
    : command.split('\n').find((line) => line.trim()) || 'command'
  const control = input.execution_id && !input.cmd ? (
    input.terminate || input.chars === '\u0003' ? 'Requested command stop' :
      input.chars ? 'Sent command input' : 'Checked command output'
  ) : undefined
  const authored = ['failed', 'cancelled', 'unknown'].includes(status) ? undefined : activityTitle
  const summary = { command: output.vql_activity ? 'command' : command, status,
    activity: vqlActivity(output, status === 'failed' || status === 'cancelled'),
    expanded: false, durationMs: typeof output.duration_ms === 'number' ? output.duration_ms : details?.durationMs,
    startedAtMs: typeof output.started_at === 'string' ? Date.parse(output.started_at) : details?.startedAtMs }
  const title = authored ?? (formulaOnly ? `${verb} ${name}` : control && details?.status === 'success' ? control : undefined)
  return { command, status, summary, title, label: title ?? commandActivityLabel(summary, summary.durationMs) }
}

/** One execution owns its command, formula/ledger results and accumulated output. */
export function AnalysisActivity({ details, isActive, leadingVisual, activityTitle, timelineActive }: {
  details: ToolActivityDetails | null
  isActive: boolean
  leadingVisual?: ReactNode
  activityTitle?: string
  timelineActive?: boolean
}) {
  const host = useContext(ToolActivityHost)
  const [expanded, setExpanded] = useState(host.initiallyExpanded)
  const panelId = useId()
  const layout = useChatScrollLayoutChange()
  const { command, status, summary, title, label } = analysisActivityPresentation(
    details, timelineActive ?? host.timelineActive, activityTitle)
  const open = host.direct || expanded
  return (
    <>
      {!host.direct && <button
        type="button"
        className="vestry-type-normal flex min-w-0 items-center gap-1.5 text-left"
        aria-expanded={expanded}
        aria-controls={panelId}
        aria-label={title}
        onClick={() => {
          layout.beginLayoutChange({
            source: 'tool-row',
            action: expanded ? 'collapse' : 'expand',
            targetId: panelId,
            label,
          })
          setExpanded(!expanded)
        }}
      >
        {leadingVisual}
        {title
          ? <Shimmer as="span" cadenced className="min-w-0 truncate" active={isActive && status === 'running'}>{title}</Shimmer>
          : <CommandActivitySummary {...summary} />}
        <ChevronRightIcon
          className={`size-3 shrink-0 text-subtle ${expanded ? 'rotate-90' : ''}`}
        />
      </button>}
      <ToolResultDisclosure
        id={panelId}
        open={open}
        className="vestry-type-normal flex min-w-0 flex-col gap-2 pb-1"
        data-analysis-activity=""
        finish={layout.finishLayoutChange}
      >
        <AnalysisDetails details={details} command={command} status={status} />
      </ToolResultDisclosure>
    </>
  )
}

const AnalysisDetails = memo(function AnalysisDetails({
  details,
  command,
  status,
}: {
  details: ToolActivityDetails | null
  command: string
  status: 'running' | 'succeeded' | 'failed' | 'cancelled' | 'unknown'
}) {
  const input = record(details?.arguments)
  const output = record(details?.output)
  const recipes = rows(input.values)
  const values = rows(output.values)
  const valuesByKey = new Map(values.map((value) => [value.key, value]))
  const ledger = rows(output.ledger_results)
  const ledgerMessages = rows(output.ledger_errors).map(error => text(error.message)).filter(Boolean)
  const stderr = record(output.stderr)
  const rawStderr = text(stderr.text)
  const diagnosticStderr = text(stderr.diagnostic_text ?? stderr.text)
  const errors = [
    ...ledgerMessages,
    text(output.error_message),
    ...(Array.isArray(output.value_errors) ? output.value_errors.map(text) : []),
  ].filter(Boolean)
  const diagnostics = [
    text(record(output.stdout).text),
    diagnosticStderr,
    ...errors,
  ]
    .filter(Boolean)
    .join('\n')
  const calculationRows = recipes.length ? recipes : values
  return (
    <>
      {calculationRows.length > 0 && (
        <dl aria-label="Calculations" className="space-y-2 vcw-activity-detail-rail">
          {calculationRows.map((recipe, index) => {
            const value = valuesByKey.get(recipe.key)
            return (
              <div key={text(recipe.key) || index} className="flex min-w-0 items-baseline gap-3">
                <dt className="min-w-0 truncate text-strong" title={text(recipe.label) || text(recipe.key)}>{text(recipe.label) || text(recipe.key)}</dt>
                <dd className="shrink-0 whitespace-nowrap">
                  {value ? (
                    text(value.currency) ? (
                      <MoneyParts amount={text(value.value)} currency={text(value.currency)} minorClassName="text-[1em] leading-[inherit]" />
                    ) : ['percent', '%'].includes(text(value.unit)) &&
                      Number.isFinite(Number(value.value)) ? (
                      `${Number(value.value).toLocaleString('en-US', { maximumFractionDigits: 2 })}%`
                    ) : (
                      `${text(value.value)} ${text(value.unit)}`
                    )
                  ) : status === 'running' ? (
                    'Calculating…'
                  ) : (
                    'No published result'
                  )}
                  {value && text(value.per_unit) ? `/${text(value.per_unit)}` : ''}
                </dd>
              </div>
            )
          })}
        </dl>
      )}
      {ledger.map((result, index) => {
        const resultRows = Array.isArray(result.rows) ? result.rows : []
        const previewRows = resultRows.slice(0, 20).map(record)
        const statements = Array.isArray(result.statements)
          ? result.statements.map(text).filter(Boolean).join(';\n')
          : ''
        if (resultRows.length === 0 && !statements) return null
        const columns = Object.keys(previewRows[0] ?? {})
        return (
          <div key={text(result.source_revision) || index} data-ledger-operation>
            {statements && (
              <pre className="overflow-x-auto whitespace-pre-wrap break-words text-subtle">
                {statements}
              </pre>
            )}
            {resultRows.length > 0 && (
              <div className="max-h-48 overflow-auto">
                <table aria-label="Ledger query results" className="w-full text-left">
                  <thead>
                    <tr>
                      {columns.map((column) => (
                        <th key={column} className="px-2 py-1 font-medium">
                          {column}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {previewRows.map((row, rowIndex) => (
                      <tr key={rowIndex}>
                        {columns.map((column) => (
                          <td key={column} className="px-2 py-1">
                            {row[column] == null
                              ? '—'
                              : typeof row[column] === 'object'
                                ? JSON.stringify(row[column])
                                : String(row[column])}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {resultRows.length > 20 && <p className="text-subtle">Showing first 20 rows</p>}
          </div>
        )
      })}
      {command ? (
        <CodexAnalysisShell
          command={command}
          output={diagnostics}
          status={status}
          exitCode={typeof output.exit_code === 'number' ? output.exit_code : null}
          validationMessage={
            Array.isArray(output.value_errors) && output.value_errors.length
              ? 'Valid results published; some values rejected'
              : output.error_code === 'analysis_result_invalid'
                ? 'Command completed; result validation failed'
                : null
          }
        />
      ) : (
        diagnostics && (
          <pre className="whitespace-pre-wrap break-words text-subtle">{diagnostics}</pre>
        )
      )}
      {diagnosticStderr !== rawStderr && (
        <details>
          <summary className="cursor-pointer text-subtle">Command stderr</summary>
          <pre className="whitespace-pre-wrap break-words">{rawStderr}</pre>
        </details>
      )}
      {details?.artifacts?.map((artifact) => (
        <p key={artifact.artifact_id}>{artifact.name}</p>
      ))}
    </>
  )
})
