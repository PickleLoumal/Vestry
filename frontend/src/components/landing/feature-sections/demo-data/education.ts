import {
  EDUCATION_90_CONFIDENCE_ROLLFORWARD,
  EDUCATION_BASE_LIABILITY,
  splitEducationLiabilityByCurrency,
} from '../../educationCapitalModel'
import { formatTableMillions, formatTablePct } from '../shared/money'

export type EducationFundingColumn = {
  year: number
  tag?: string
  highlight?: boolean
  hkdK12: number
  usdUniversity: number
  totalOutflow: number
  openingBalance: number
  topUp: number
  capitalAfterOutflow: number
  stageReturn: number
  growth: number
  closingBalance: number
}

export const EDUCATION_FUNDING_COLUMNS: EducationFundingColumn[] = [
  { year: 2026, tag: 'Start' },
  { year: 2029, tag: 'Two in HKIS' },
  { year: 2038, tag: 'Transition' },
  { year: 2042, tag: 'Peak outflow', highlight: true },
  { year: 2045, tag: 'B final' },
].map((column) => {
  const totalOutflow = EDUCATION_BASE_LIABILITY[column.year]
  const rollForward = EDUCATION_90_CONFIDENCE_ROLLFORWARD.find((row) => row.year === column.year)
  const { hkdVal, usdVal } = splitEducationLiabilityByCurrency(column.year, totalOutflow)
  const openingBalance = rollForward?.opening ?? 0
  const topUp = rollForward?.contribution ?? 0
  const capitalAfterOutflow = Math.max(0, openingBalance + topUp - totalOutflow)
  const growth = rollForward?.growth ?? 0

  return {
    ...column,
    hkdK12: hkdVal,
    usdUniversity: usdVal,
    totalOutflow,
    openingBalance,
    topUp,
    capitalAfterOutflow,
    stageReturn: capitalAfterOutflow > 0 ? growth / capitalAfterOutflow : 0,
    growth,
    closingBalance: rollForward?.closing ?? 0,
  }
})

export const EDUCATION_EXPENSE_DETAIL = Object.keys(EDUCATION_BASE_LIABILITY)
  .map(Number)
  .reduce(
    (acc, year) => {
      const totalOutflow = EDUCATION_BASE_LIABILITY[year]
      const { hkdVal, usdVal } = splitEducationLiabilityByCurrency(year, totalOutflow)
      return {
        hkdK12: acc.hkdK12 + hkdVal,
        usdUniversity: acc.usdUniversity + usdVal,
        nominalTotal: acc.nominalTotal + totalOutflow,
      }
    },
    { hkdK12: 0, usdUniversity: 0, nominalTotal: 0 }
  )

export const EDUCATION_SOURCE_STACK = [
  'hkis.edu.hk',
  'collegeboard.org',
  'jpmorgan.com',
  'vanguard.com',
] as const

export const EDUCATION_SOURCE_COUNT = 8

export const EDUCATION_FUNDING_LINES: {
  label: string
  focus?: boolean
  strong?: boolean
  cell: (column: EducationFundingColumn) => string
}[] = [
  {
    label: 'Total outflow',
    focus: true,
    cell: (column) => formatTableMillions(column.totalOutflow),
  },
  { label: 'HKD K-12', cell: (column) => formatTableMillions(column.hkdK12) },
  {
    label: 'USD university',
    cell: (column) => (column.usdUniversity ? formatTableMillions(column.usdUniversity) : '—'),
  },
  {
    label: 'Opening capital',
    cell: (column) => formatTableMillions(column.openingBalance),
  },
  {
    label: 'Top-up',
    cell: (column) => (column.topUp ? formatTableMillions(column.topUp, '+') : '—'),
  },
  {
    label: 'Capital after outflow',
    cell: (column) => formatTableMillions(column.capitalAfterOutflow),
  },
  {
    label: 'Stage return μ',
    cell: (column) => formatTablePct(column.stageReturn),
  },
  {
    label: 'Investment growth',
    cell: (column) => (column.growth ? formatTableMillions(column.growth, '+') : '—'),
  },
  {
    label: 'Closing balance',
    strong: true,
    cell: (column) => formatTableMillions(column.closingBalance),
  },
]
