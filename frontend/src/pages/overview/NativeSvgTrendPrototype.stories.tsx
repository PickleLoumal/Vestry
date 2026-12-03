import type { Meta, StoryObj } from '@storybook/react-vite'

type TrendPoint = {
  label: string
  value: number
  showLabel?: boolean
}

type NativeSvgTrendPrototypeProps = {
  strokeColor: string
  metricLabel: string
  periodLabel: string
  amount: string
  change: string
}

const DAILY_NET_WORTH: TrendPoint[] = [
  { label: 'Jul 1', value: 84_120, showLabel: true },
  { label: 'Jul 2', value: 80_820 },
  { label: 'Jul 3', value: 72_480 },
  { label: 'Jul 4', value: 71_940 },
  { label: 'Jul 5', value: 83_860 },
  { label: 'Jul 6', value: 84_420 },
  { label: 'Jul 7', value: 83_690 },
  { label: 'Jul 8', value: 83_120, showLabel: true },
  { label: 'Jul 9', value: 82_740 },
  { label: 'Jul 10', value: 82_620 },
  { label: 'Jul 11', value: 82_510 },
  { label: 'Jul 12', value: 81_980 },
  { label: 'Jul 13', value: 81_890 },
  { label: 'Jul 14', value: 81_720 },
  { label: 'Jul 15', value: 81_540, showLabel: true },
  { label: 'Jul 16', value: 80_780 },
  { label: 'Jul 17', value: 80_120 },
  { label: 'Jul 18', value: 79_690 },
  { label: 'Jul 19', value: 79_420 },
  { label: 'Jul 20', value: 78_980 },
  { label: 'Jul 21', value: 90_240 },
  { label: 'Jul 22', value: 93_420, showLabel: true },
  { label: 'Jul 23', value: 91_520 },
  { label: 'Jul 24', value: 91_080 },
  { label: 'Jul 25', value: 90_940 },
  { label: 'Jul 26', value: 89_780 },
  { label: 'Jul 27', value: 89_520 },
  { label: 'Jul 28', value: 89_430 },
  { label: 'Jul 29', value: 89_310 },
  { label: 'Jul 30', value: 93_144.81, showLabel: true },
]

const VIEWBOX_WIDTH = 960
const VIEWBOX_HEIGHT = 276
const PLOT_TOP = 12
const PLOT_BOTTOM = 224
const PLOT_LEFT = 4
const PLOT_RIGHT = 956

function chartCoordinates(points: TrendPoint[]) {
  const values = points.map((point) => point.value)
  const lowest = Math.min(...values)
  const highest = Math.max(...values)
  const rawRange = Math.max(highest - lowest, 1)
  const domainMin = lowest - rawRange * 0.12
  const domainMax = highest + rawRange * 0.12
  const domainRange = domainMax - domainMin

  return points.map((point, index) => {
    const x = PLOT_LEFT + (index / Math.max(points.length - 1, 1)) * (PLOT_RIGHT - PLOT_LEFT)
    const y = PLOT_BOTTOM - ((point.value - domainMin) / domainRange) * (PLOT_BOTTOM - PLOT_TOP)
    return { ...point, x, y }
  })
}

function linePath(points: ReturnType<typeof chartCoordinates>) {
  return points
    .map((point, index) => `${index === 0 ? 'M' : 'L'} ${point.x.toFixed(2)} ${point.y.toFixed(2)}`)
    .join(' ')
}

function NativeSvgTrendPrototype({
  strokeColor,
  metricLabel,
  periodLabel,
  amount,
  change,
}: NativeSvgTrendPrototypeProps) {
  const points = chartCoordinates(DAILY_NET_WORTH)
  const path = linePath(points)

  return (
    <article className="w-full max-w-[1120px] overflow-hidden rounded-[16px] border border-zinc-200/80 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.025)]">
      <header className="flex min-w-0 items-start justify-between gap-6 px-7 pt-6">
        <div className="min-w-0">
          <p className="vestry-type-small text-zinc-500">{metricLabel}</p>
          <div className="mt-2 flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1">
            <p className="vestry-type-money tabular-nums text-zinc-950">{amount}</p>
            <p className="text-[13px] font-medium tabular-nums text-emerald-600">
              {change}
              <span className="ml-1" aria-hidden>
                ↗
              </span>
            </p>
          </div>
        </div>
        <p className="vestry-type-small shrink-0 pt-0.5 text-zinc-500">{periodLabel}</p>
      </header>

      <div className="px-7 pb-4 pt-4">
        <svg
          viewBox={`0 0 ${VIEWBOX_WIDTH} ${VIEWBOX_HEIGHT}`}
          className="block h-auto w-full overflow-visible"
          role="img"
          aria-label={`${metricLabel} trend for ${periodLabel}`}
        >
          <path
            d={path}
            fill="none"
            stroke={strokeColor}
            strokeWidth="2.25"
            strokeLinecap="round"
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
          />

          {points
            .filter((point) => point.showLabel)
            .map((point, index, labels) => (
              <text
                key={point.label}
                x={point.x}
                y={260}
                textAnchor={index === 0 ? 'start' : index === labels.length - 1 ? 'end' : 'middle'}
                className="fill-zinc-400 text-[12px] tabular-nums"
              >
                {point.label}
              </text>
            ))}
        </svg>
      </div>
    </article>
  )
}

const meta = {
  title: 'Overview/Native SVG Trend Prototype',
  component: NativeSvgTrendPrototype,
  decorators: [
    (Story) => (
      <div className="min-h-screen bg-zinc-50 p-8">
        <div className="mx-auto flex min-h-[720px] max-w-[1280px] items-center justify-center">
          <Story />
        </div>
      </div>
    ),
  ],
  parameters: {
    layout: 'fullscreen',
  },
  args: {
    strokeColor: '#059669',
    metricLabel: 'Net worth',
    periodLabel: 'Jul 01 – Jul 30',
    amount: '93,144.81 HKD',
    change: '+14.5%',
  },
  argTypes: {
    strokeColor: { control: 'color' },
    metricLabel: { control: 'text' },
    periodLabel: { control: 'text' },
    amount: { control: 'text' },
    change: { control: 'text' },
  },
} satisfies Meta<typeof NativeSvgTrendPrototype>

export default meta

type Story = StoryObj<typeof meta>

export const VestryNetWorth: Story = {}

export const ReferenceBlue: Story = {
  args: {
    strokeColor: '#4895ef',
  },
}
