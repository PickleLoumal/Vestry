import type { Chart, Plugin } from 'chart.js'

/** Optional per-chart hook from `options.plugins.spendingCrosshair.onLeave`. */
export type SpendingCrosshairPluginOptions = {
  onLeave?: () => void
}

const hoverIndexByChart = new WeakMap<Chart, number | null>()

const canvasLeaveUnsubByChart = new WeakMap<Chart, () => void>()

/** Must run from chart `onHover` before each render so `afterDatasetsDraw` sees the index. */
export function setSpendingChartHoverIndex(chart: Chart, index: number | null): void {
  hoverIndexByChart.set(chart, index)
}

const FALLBACK_ACCENT = '#EAB308'

function resolveHoverAccent(chart: Chart): string {
  const raw = chart.data.datasets[0]?.borderColor
  if (typeof raw === 'string' && raw.length > 0) {
    return raw
  }
  if (Array.isArray(raw) && raw.length > 0 && typeof raw[0] === 'string' && raw[0].length > 0) {
    return raw[0]
  }
  return FALLBACK_ACCENT
}

export const spendingCrosshairPlugin: Plugin<'line' | 'bar'> = {
  id: 'spendingCrosshair',
  afterInit(chart) {
    const onLeave = () => {
      hoverIndexByChart.set(chart, null)
      chart.canvas.style.cursor = 'default'
      const raw = chart.options.plugins as Record<string, unknown> | undefined
      const opts = raw?.spendingCrosshair as SpendingCrosshairPluginOptions | undefined
      opts?.onLeave?.()
      chart.update('none')
    }
    chart.canvas.addEventListener('mouseleave', onLeave)
    canvasLeaveUnsubByChart.set(chart, () => {
      chart.canvas.removeEventListener('mouseleave', onLeave)
    })
  },
  beforeDestroy(chart) {
    canvasLeaveUnsubByChart.get(chart)?.()
    canvasLeaveUnsubByChart.delete(chart)
    hoverIndexByChart.delete(chart)
  },
  afterDatasetsDraw(chart) {
    const idx = hoverIndexByChart.get(chart)
    if (idx == null) return

    const meta = chart.getDatasetMeta(0)
    const element = meta.data[idx]
    if (!element) return

    const { x, y } = element.getProps(['x', 'y'], true)
    const ctx = chart.ctx

    ctx.save()

    const R_OUT = 4
    const R_IN = 2.5

    ctx.beginPath()
    ctx.fillStyle = getComputedStyle(chart.canvas).getPropertyValue('--card').trim() || '#ffffff'
    ctx.arc(x, y, R_OUT, 0, Math.PI * 2)
    ctx.fill()

    ctx.beginPath()
    ctx.fillStyle = resolveHoverAccent(chart)
    ctx.arc(x, y, R_IN, 0, Math.PI * 2)
    ctx.fill()

    ctx.restore()
  },
}
