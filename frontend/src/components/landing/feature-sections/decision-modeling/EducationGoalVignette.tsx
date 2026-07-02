import { cn } from '@/lib/utils'

import {
  EDUCATION_BASE_LIABILITY,
  EDUCATION_HONEST,
  splitEducationLiabilityByCurrency,
} from '../../educationCapitalModel'
import { AppWindow, UserBubble } from '../../primitives'
import {
  EDUCATION_EXPENSE_DETAIL,
  EDUCATION_FUNDING_COLUMNS,
  EDUCATION_FUNDING_LINES,
  EDUCATION_SOURCE_COUNT,
  EDUCATION_SOURCE_STACK,
} from '../demo-data/education'
import { HkdAmount } from '../shared/HkdAmount'
import { SourceIconStack } from '../shared/SourceIconStack'
import { hkdMAmount } from '../shared/money'

function EducationSourcesStack() {
  return <SourceIconStack domains={EDUCATION_SOURCE_STACK} count={EDUCATION_SOURCE_COUNT} />
}

function EducationExpenseDetailCard() {
  return (
    <div className="rounded-2xl bg-white p-3.5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)] ring-1 ring-zinc-900/5">
      <div className="flex items-center gap-4">
        <div className="flex size-[92px] shrink-0 items-center justify-center rounded-xl bg-zinc-50">
          <div className="flex h-[58px] w-[64px] items-end gap-1.5" aria-hidden>
            <span className="h-[18px] flex-1 rounded-sm bg-zinc-300" />
            <span className="h-[28px] flex-1 rounded-sm bg-zinc-300" />
            <span className="h-[38px] flex-1 rounded-sm bg-zinc-500" />
            <span className="h-[54px] flex-1 rounded-sm bg-zinc-900" />
          </div>
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-[15px] font-semibold leading-tight tracking-tight text-zinc-900">
            Education ladder
          </div>
          <div className="mt-0.5 text-[12px] tracking-tight text-zinc-400">
            HKIS K-12 + US university
          </div>
          <div className="mt-1.5 flex items-baseline justify-between gap-2 text-[15px] font-medium proportional-nums tracking-tight text-zinc-900">
            <HkdAmount
              amount={hkdMAmount(EDUCATION_HONEST.realPresentValue)}
              className="proportional-nums"
            />
            <span className="text-[11px] font-normal text-zinc-400">
              {EDUCATION_HONEST.horizonStart}–{EDUCATION_HONEST.horizonEnd}
            </span>
          </div>
        </div>
      </div>

      <div className="my-3 border-t border-zinc-100" />

      <div className="space-y-2 text-[11px] tracking-tight">
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-zinc-500">HKIS K-12 nominal bills</span>
          <span className="font-medium tabular-nums text-zinc-900">
            <HkdAmount amount={hkdMAmount(EDUCATION_EXPENSE_DETAIL.hkdK12)} />
          </span>
        </div>
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-zinc-500">US university nominal bills</span>
          <span className="font-medium tabular-nums text-zinc-900">
            <HkdAmount amount={hkdMAmount(EDUCATION_EXPENSE_DETAIL.usdUniversity)} />
          </span>
        </div>
      </div>

      <div className="mt-3 flex items-center justify-end gap-3 border-t border-zinc-100 pt-3">
        <div className="text-right">
          <div className="text-[10px] tracking-tight text-zinc-400">Nominal outflow total</div>
          <div className="mt-0.5 text-[15px] font-medium proportional-nums tracking-tight text-zinc-900">
            <HkdAmount
              amount={hkdMAmount(EDUCATION_EXPENSE_DETAIL.nominalTotal)}
              className="proportional-nums"
            />
          </div>
        </div>
      </div>
    </div>
  )
}

function EducationLiabilityMiniFigure() {
  const years = Object.keys(EDUCATION_BASE_LIABILITY)
    .map(Number)
    .sort((a, b) => a - b)
  const max = Math.max(...years.map((year) => EDUCATION_BASE_LIABILITY[year]))
  const width = 360
  const height = 118
  const padTop = 10
  const padBottom = 20
  const gap = 3
  const barWidth = (width - (years.length - 1) * gap) / years.length
  const plotHeight = height - padTop - padBottom
  const labelYears = new Set([2026, 2038, 2042, 2045])

  return (
    <div className="mt-5">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full"
        role="img"
        aria-label="Multi-currency education outflow from 2026 to 2045"
      >
        {years.map((year, index) => {
          const totalValue = EDUCATION_BASE_LIABILITY[year]
          const x = index * (barWidth + gap)
          const isPeak = year === EDUCATION_HONEST.peakYear
          const { hkdVal, usdVal } = splitEducationLiabilityByCurrency(year, totalValue)
          const hkdHeight = (hkdVal / max) * plotHeight
          const usdHeight = (usdVal / max) * plotHeight

          return (
            <g key={year}>
              {hkdVal > 0 ? (
                <rect
                  x={x}
                  y={padTop + plotHeight - hkdHeight}
                  width={barWidth}
                  height={hkdHeight}
                  rx={1}
                  className="fill-zinc-300"
                />
              ) : null}
              {usdVal > 0 ? (
                <rect
                  x={x}
                  y={padTop + plotHeight - hkdHeight - usdHeight}
                  width={barWidth}
                  height={usdHeight}
                  rx={1}
                  className={isPeak ? 'fill-zinc-800' : 'fill-zinc-500'}
                />
              ) : null}
              {labelYears.has(year) ? (
                <text
                  x={x + barWidth / 2}
                  y={height - 7}
                  textAnchor="middle"
                  className={cn('fill-zinc-400 text-[8px]', isPeak && 'fill-zinc-700')}
                >
                  {`'${String(year).slice(2)}`}
                </text>
              ) : null}
            </g>
          )
        })}
      </svg>
      <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[9px] tracking-tight text-zinc-400">
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2 rounded-[2px] bg-zinc-300" aria-hidden />
          HKD K-12
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2 rounded-[2px] bg-zinc-500" aria-hidden />
          USD university
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2 rounded-[2px] bg-zinc-800" aria-hidden />
          Peak 2042
        </span>
      </div>
    </div>
  )
}

function EducationFundingTable() {
  return (
    <div className="mt-5">
      <div className="-mx-1 overflow-x-auto">
        <table className="w-full min-w-[360px] border-collapse text-right text-[11px] tabular-nums">
          <thead>
            <tr className="border-b border-zinc-200">
              <th className="py-1.5 pl-3 pr-2 text-left" aria-hidden />
              {EDUCATION_FUNDING_COLUMNS.map((column) => (
                <th
                  key={column.year}
                  className={cn('px-1.5 py-1.5 font-medium', column.highlight && 'bg-zinc-50')}
                >
                  {column.tag ? (
                    <span className="block text-[9px] font-normal tracking-tight text-zinc-400">
                      {column.tag}
                    </span>
                  ) : null}
                  <span className="text-zinc-600">{`'${String(column.year).slice(2)}`}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-100">
            {EDUCATION_FUNDING_LINES.map((line) => (
              <tr
                key={line.label}
                className={cn(
                  line.focus
                    ? 'bg-zinc-50 font-semibold text-zinc-950'
                    : line.strong
                      ? 'font-semibold text-zinc-900'
                      : 'text-zinc-600'
                )}
              >
                <td
                  className={cn(
                    'whitespace-nowrap py-1.5 pl-3 pr-2 text-left font-normal',
                    line.focus ? 'text-zinc-900' : 'text-zinc-500'
                  )}
                >
                  {line.label}
                </td>
                {EDUCATION_FUNDING_COLUMNS.map((column) => (
                  <td
                    key={column.year}
                    className={cn(
                      'px-1.5 py-1.5',
                      column.highlight && !line.focus && 'bg-zinc-50/60'
                    )}
                  >
                    {line.cell(column)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export function EducationGoalVignette() {
  return (
    <div className="flex flex-col gap-5">
      <UserBubble>
        I have 9.6M set aside today. If I need to cover HKIS K-12 and US university, how should I
        plan it?
      </UserBubble>

      <EducationExpenseDetailCard />

      <AppWindow>
        <EducationLiabilityMiniFigure />
        <EducationFundingTable />
      </AppWindow>
      <EducationSourcesStack />
    </div>
  )
}
