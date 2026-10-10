import { GoalMetricChart, GoalMetricValue } from '@/components/goals/GoalMetricChart'
import { type ComponentRegistry, JSONUIProvider, Renderer } from '@json-render/react'
import { type ArtifactPayload, GENUI_MIME, type GenUiDocument } from '@vestry/runtime-contracts'
import { createContext, memo, useContext, useMemo, type ReactNode } from 'react'
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts'

const COLORS = [
  '#2e9bf4',
  '#8b5cf6',
  '#f59e0b',
  '#14b8a6',
  '#f97316',
  '#6366f1',
  '#ec4899',
  '#84a12f',
]
const ChartContext = createContext<{
  document: GenUiDocument
  renderEvidence?: (id: string, value: ReactNode) => ReactNode
} | null>(null)

function BoundChart({ datasetId, pie }: { datasetId: string; pie: boolean }) {
  const context = useContext(ChartContext)
  if (!context) throw new Error('Missing chart data')
  const dataset = context.document.datasets[datasetId]
  const points = useMemo(
    () =>
      dataset.points.map((point) => ({
        ...point,
        date: point.label,
        raw: point.value,
        value: Number(point.value),
        health: 'unknown',
      })),
    [dataset]
  )
  return (
    <section className="min-w-0" aria-label={dataset.title}>
      <h3 className="mb-3 text-sm font-medium">{dataset.title}</h3>
      {pie ? (
        <figure className="h-72" aria-label={`${dataset.title} pie chart`}>
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie
                data={points}
                dataKey="value"
                nameKey="label"
                outerRadius="85%"
                isAnimationActive={false}
              >
                {points.map((point, index) => (
                  <Cell key={point.evidence_id} fill={COLORS[index % COLORS.length]} />
                ))}
              </Pie>
              <Tooltip
                isAnimationActive={false}
                content={({ active, payload }) => {
                  const point = payload?.[0]?.payload
                  return active && point ? (
                    <div className="rounded-md bg-background px-3 py-2 text-xs shadow-lg ring-1 ring-foreground/10">
                      <span className="mr-3 text-muted-foreground">{point.label}</span>
                      <GoalMetricValue value={point.raw} unit={dataset.unit} />
                    </div>
                  ) : null
                }}
              />
            </PieChart>
          </ResponsiveContainer>
        </figure>
      ) : (
        <GoalMetricChart title={dataset.title} unit={dataset.unit} points={points} />
      )}
      <details className="mt-3 text-xs text-muted-foreground">
        <summary className="cursor-pointer">View data and sources</summary>
        <table className="mt-2 w-full text-left">
          <tbody>
            {dataset.points.map((point, index) => (
              <tr key={point.evidence_id}>
                <th scope="row" className="py-1 font-normal">
                  {pie && (
                    <span
                      aria-hidden
                      className="mr-2 inline-block size-2 rounded-full"
                      style={{ backgroundColor: COLORS[index % COLORS.length] }}
                    />
                  )}
                  {point.label}
                </th>
                <td className="text-right tabular-nums">
                  {context.renderEvidence?.(
                    point.evidence_id,
                    <GoalMetricValue value={point.value} unit={dataset.unit} />
                  ) ?? <GoalMetricValue value={point.value} unit={dataset.unit} />}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </section>
  )
}
const registry: ComponentRegistry = {
  Stack: ({ children }) => <div className="grid gap-6">{children}</div>,
  Grid: ({ children, element }) => (
    <div
      className={`grid grid-cols-1 gap-6 ${element.props.columns === 3 ? 'lg:grid-cols-3' : 'md:grid-cols-2'}`}
    >
      {children}
    </div>
  ),
  LineChart: ({ element }) => <BoundChart datasetId={element.props.datasetId} pie={false} />,
  PieChart: ({ element }) => <BoundChart datasetId={element.props.datasetId} pie />,
}

export const GenUiArtifact = memo(function GenUiArtifact({
  artifact,
  renderEvidence,
}: { artifact: ArtifactPayload; renderEvidence?: (id: string, value: ReactNode) => ReactNode }) {
  if (artifact.content.kind !== 'inline') throw new Error('GenUI requires inline data')
  // ArtifactPayloadSchema validates the spec and bindings at the transport boundary.
  // Rendering and revision selection share that validated object without reparsing it.
  const document = artifact.content.data as unknown as GenUiDocument
  const context = useMemo(() => ({ document, renderEvidence }), [document, renderEvidence])
  return (
    <ChartContext.Provider value={context}>
      <div
        className="my-6"
        data-genui-view={document.view_id}
        data-genui-revision={document.revision}
      >
        {document.status === 'incomplete' && (
          <p role="status" className="mb-3 text-sm text-muted-foreground">
            The chart composition is incomplete.
          </p>
        )}
        {document.spec.elements[document.spec.root].children.length ? (
          <JSONUIProvider registry={registry} initialState={document.spec.state}>
            <Renderer spec={document.spec} registry={registry} />
          </JSONUIProvider>
        ) : (
          <p className="text-sm text-muted-foreground">Charts removed.</p>
        )}
      </div>
    </ChartContext.Provider>
  )
})

export function latestGenUiArtifacts(artifacts: readonly ArtifactPayload[]): ArtifactPayload[] {
  const views = new Map<string, { artifact: ArtifactPayload; revision: number }>()
  for (const artifact of artifacts) {
    if (artifact.mime !== GENUI_MIME || artifact.content.kind !== 'inline') continue
    const document = artifact.content.data as unknown as GenUiDocument
    const current = views.get(document.view_id)
    if (!current || current.revision <= document.revision)
      views.set(document.view_id, { artifact, revision: document.revision })
  }
  return [...views.values()].map((entry) => entry.artifact)
}
