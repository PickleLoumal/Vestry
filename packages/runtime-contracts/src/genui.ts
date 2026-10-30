import { z } from 'zod'

export const GENUI_MIME = 'application/vnd.vestry.genui+json'
const PointSchema = z
  .object({
    label: z.string(),
    value: z.string().refine((value) => value.trim() !== '' && Number.isFinite(Number(value))),
    evidence_id: z.string().min(1),
  })
  .strict()
export const ChartDatasetSchema = z
  .object({
    title: z.string(),
    unit: z.string(),
    axis: z.enum(['time', 'category']),
    points: z.array(PointSchema).min(1),
  })
  .strict()
export const GenUiDocumentSchema = z
  .object({
    schema_version: z.literal(1),
    view_id: z.string().min(1),
    revision: z.number().int().min(1),
    previous_artifact_id: z.string().nullable(),
    spec: z
      .object({
        root: z.string(),
        state: z.record(z.string(), z.unknown()).default({}),
        elements: z.record(
          z.string(),
          z
            .object({
              type: z.enum(['Stack', 'Grid', 'LineChart', 'PieChart']),
              props: z.record(z.string(), z.union([z.string(), z.number().int()])),
              children: z.array(z.string()).default([]),
            })
            .strict()
        ),
      })
      .strict(),
    datasets: z.record(z.string(), ChartDatasetSchema),
    status: z.enum(['composing', 'complete', 'incomplete']).default('complete'),
  })
  .strict()
  .superRefine((ui, ctx) => {
    const fail = (message: string) => ctx.addIssue({ code: 'custom', message })
    const root = ui.spec.elements[ui.spec.root]
    if (!root || !['Stack', 'Grid'].includes(root.type)) return fail('GenUI requires a layout root')
    const visited = new Set<string>()
    const used = new Set<string>()
    const visit = (id: string): void => {
      const element = ui.spec.elements[id]
      if (!element || visited.has(id)) return fail('Missing, shared or cyclic element')
      visited.add(id)
      if (element.type === 'Stack' || element.type === 'Grid') {
        if (
          element.type === 'Stack'
            ? Object.keys(element.props).length !== 0
            : Object.keys(element.props).join() !== 'columns' ||
              ![2, 3].includes(Number(element.props.columns))
        )
          fail('Invalid layout props')
        element.children.forEach(visit)
        return
      }
      if (element.children.length || Object.keys(element.props).join() !== 'datasetId')
        return fail('Invalid chart component')
      const datasetId = String(element.props.datasetId)
      const dataset = ui.datasets[datasetId]
      if (!dataset) return fail('Unknown chart dataset')
      used.add(datasetId)
      if (element.type === 'LineChart' && dataset.axis !== 'time')
        fail('Line chart requires time data')
      if (
        element.type === 'PieChart' &&
        (dataset.axis !== 'category' ||
          dataset.points.some((p) => Number(p.value) < 0) ||
          !dataset.points.some((p) => Number(p.value) > 0))
      )
        fail('Pie chart requires nonnegative parts with a positive total')
    }
    visit(ui.spec.root)
    if (visited.size !== Object.keys(ui.spec.elements).length) fail('Unreachable element')
    if (used.size !== Object.keys(ui.datasets).length) fail('Unused chart datasets')
  })
export type GenUiDocument = z.infer<typeof GenUiDocumentSchema>
export type ChartDataset = z.infer<typeof ChartDatasetSchema>
