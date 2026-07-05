import type { FactRow } from '@/shared/api/streaming'

export type FactMetaRow = {
  label: string
  value: string
}

export type PresentedFactDisplay = {
  title: string
  meta: FactMetaRow[]
}

const distributionTitles = new Map([
  ['p75', 'Budget P75'],
  ['p90', 'Budget P90'],
  ['p95', 'Budget P95'],
  ['reserve_hint', 'Budget reserve hint'],
])

const calculationMetaLabels = new Map([
  ['period', 'Period'],
  ['categories', 'Categories'],
  ['group_by', 'Group by'],
  ['category_type', 'Category type'],
  ['active_months', 'Active months'],
  ['zero_months', 'Zero months'],
])

const balanceTitles = new Map([
  ['balance.net_worth', 'Net worth'],
  ['metrics.net_worth.net_worth', 'Net worth'],
  ['balance.total_assets', 'Total assets'],
  ['metrics.net_worth.total_assets', 'Total assets'],
  ['balance.total_liabilities', 'Total liabilities'],
  ['metrics.net_worth.total_liabilities', 'Total liabilities'],
  ['balance.liquid_assets', 'Liquid assets'],
  ['metrics.net_worth.financial_structure.liquid_assets', 'Liquid assets'],
])

const cashflowTitles = new Map([
  ['Burn Rate', 'Burn rate'],
  ['Avg Monthly Income', 'Average monthly income'],
  ['Avg Monthly Expense', 'Average monthly expense'],
  ['Avg Monthly Net Flow', 'Average monthly net flow'],
])

const sourceLabels = new Map([
  ['ledger_sql/get_net_worth', 'Net worth ledger'],
  ['ledger_sql/get_monthly_cashflow', 'Monthly cash flow'],
  ['ledger_sql/get_expenses_by_period', 'Expenses by period'],
  ['ledger_sql/get_income_by_period', 'Income by period'],
  ['GET /transactions/recent-spending', 'Recent spending lookup'],
  ['GET /accounts/read-summary', 'Account summary'],
])

const cleanDisplayValue = (value: string): string => value.trim().replace(/_/g, ' ')

const nonEmpty = (value: string | null | undefined): string | null => {
  const trimmed = value?.trim()
  return trimmed ? trimmed : null
}

const rawFieldAt = (fact: FactRow, index: number): string | null =>
  nonEmpty(fact.raw_fields?.[index] ?? null)

const metadataString = (fact: FactRow, key: string): string | null => {
  const value = fact.metadata?.[key]
  return typeof value === 'string' ? nonEmpty(value) : null
}

const metadataDisplayValue = (fact: FactRow, key: string): string | null => {
  const value = fact.metadata?.[key]
  if (typeof value === 'string') return nonEmpty(value)
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  return null
}

const readableSource = (fact: FactRow): string | null => {
  if (fact.api_endpoint) {
    const apiLabel = sourceLabels.get(fact.api_endpoint)
    if (apiLabel) return apiLabel
  }
  if (fact.tool_name === 'ledger_accounts_read') return 'Account summary'
  if (fact.tool_name === 'quant_get_income') return 'Income by period'
  if (fact.tool_name === 'quant_get_expenses') return 'Expenses by period'
  if (fact.tool_name === 'quant_get_balance') return 'Net worth ledger'
  if (fact.tool_name === 'quant_deep_scan') return 'Financial scan'
  if (fact.tool_name === 'quant_get_budget_diagnostics') return 'Budget diagnostics'
  if (fact.tool_name === 'ledger_recent_spending_read') return 'Recent spending lookup'
  return null
}

const normalizeFormula = (method: string): string => {
  const withoutWindow = method.replace(/\([^)]*cash flow\)/gi, '').trim()
  return withoutWindow
    .replace(/^avg\b/i, 'average')
    .replace(/\bavg\b/gi, 'average')
    .replace(/\s+/g, ' ')
    .replace(/\.$/, '')
}

const windowFromLabel = (label: string): string | null => {
  const match = label.match(/\((\d+)-mo\)/i)
  return match?.[1] ? `${match[1]} months` : null
}

const windowFromCalculationMethod = (method: string | null | undefined): string | null => {
  const match = method?.match(/\((\d+)-mo\s+([^)]*)\)/i)
  if (!match?.[1] || !match[2]) return null
  return `${match[1]}-month ${cleanDisplayValue(match[2])}`
}

const formulaWindowMeta = (fact: FactRow): FactMetaRow[] => {
  const method = fact.calculation_method?.trim() ?? ''
  const window = windowFromCalculationMethod(method) ?? windowFromLabel(fact.label)
  return withSource(fact, [
    method ? { label: 'Formula', value: normalizeFormula(method) } : null,
    window ? { label: 'Window', value: window } : null,
  ])
}

const emergencyCoverageMeta = (fact: FactRow): FactMetaRow[] => {
  const method = fact.calculation_method?.trim() ?? ''
  const formula = method.split(';')[0] ?? method
  const assumption = method.toLowerCase().includes('income stops') ? 'Income stops' : null
  const window = windowFromLabel(fact.label)
  return withSource(fact, [
    formula ? { label: 'Formula', value: normalizeFormula(formula) } : null,
    assumption ? { label: 'Assumption', value: assumption } : null,
    window ? { label: 'Window', value: window } : null,
  ])
}

const labelMatch = (label: string, pattern: RegExp): string | null => {
  const match = label.match(pattern)
  return nonEmpty(match?.[1])
}

const withSource = (fact: FactRow, rows: Array<FactMetaRow | null>): FactMetaRow[] => {
  const source = readableSource(fact)
  return [...rows, source ? { label: 'Source', value: source } : null].filter(
    (row): row is FactMetaRow => row !== null
  )
}

export const isBudgetDiagnosticsFact = (fact: FactRow): boolean =>
  fact.tool_name === 'quant_get_budget_diagnostics' ||
  fact.api_endpoint === 'ledger_sql/get_budget_category_diagnostics' ||
  Boolean(fact.field_path?.startsWith('budget_diagnostics.')) ||
  Boolean(fact.group?.startsWith('budget_category'))

const categoryFromLabel = (label: string): string | null =>
  labelMatch(label, /^Budget (?:Avg|P75|P90|P95|Reserve Hint):\s*(.+)$/i)

const monthlyPartsFromLabel = (
  label: string
): { category: string | null; month: string | null } => {
  const match = label.match(/^Budget Monthly:\s*(?:(.+)\s+)?(\d{4}-\d{2})$/i)
  return {
    category: nonEmpty(match?.[1]),
    month: nonEmpty(match?.[2]),
  }
}

const monthFromFieldPath = (fieldPath: string | null | undefined): string | null => {
  const parts = fieldPath?.split('.') ?? []
  const monthlyIndex = parts.indexOf('monthly_amounts')
  return monthlyIndex >= 0 ? nonEmpty(parts[monthlyIndex + 1]) : null
}

const distributionKeyFromFieldPath = (fieldPath: string | null | undefined): string | null => {
  const key = fieldPath?.split('.').at(-1)
  return key && distributionTitles.has(key) ? key : null
}

const budgetTitleFromFact = (fact: FactRow): string | null => {
  if (fact.group === 'budget_category_monthly') return 'Budget monthly amount'
  if (fact.group === 'budget_category') return 'Budget average'
  if (fact.group === 'budget_category_distribution') {
    const key = distributionKeyFromFieldPath(fact.field_path)
    if (key) return distributionTitles.get(key) ?? null
  }

  if (/^Budget Monthly:/i.test(fact.label)) return 'Budget monthly amount'
  if (/^Budget Avg(?::|$)/i.test(fact.label)) return 'Budget average'

  const distributionMatch = fact.label.match(/^Budget (P75|P90|P95|Reserve Hint)(?::|$)/i)
  if (!distributionMatch) return null
  const key = distributionMatch[1]?.toLowerCase().replace(/ /g, '_')
  return key ? (distributionTitles.get(key) ?? null) : null
}

const calculationMetaRows = (method: string | null | undefined): FactMetaRow[] => {
  if (!method?.trim()) return []

  return method
    .split(';')
    .map((part) => part.trim())
    .map((part) => {
      const [rawKey, ...rawValueParts] = part.split('=')
      const key = rawKey?.trim().toLowerCase()
      const value = cleanDisplayValue(rawValueParts.join('=').trim())
      const label = key ? calculationMetaLabels.get(key) : undefined
      return label && value ? { label, value } : null
    })
    .filter((row): row is FactMetaRow => row !== null)
}

export const getBudgetFactDisplay = (fact: FactRow): PresentedFactDisplay | null => {
  if (!isBudgetDiagnosticsFact(fact)) return null

  if (/^Budget Avg Income$/i.test(fact.label)) {
    return { title: 'Budget average income', meta: withSource(fact, []) }
  }
  if (/^Budget Avg Expense$/i.test(fact.label)) {
    return { title: 'Budget average expense', meta: withSource(fact, []) }
  }
  if (/^Budget Avg Net Flow$/i.test(fact.label)) {
    return { title: 'Budget average net flow', meta: withSource(fact, []) }
  }

  const title = budgetTitleFromFact(fact)
  if (!title) return null

  const monthlyLabelParts = monthlyPartsFromLabel(fact.label)
  const isMonthly = title === 'Budget monthly amount'
  const category =
    rawFieldAt(fact, 0) ?? (isMonthly ? monthlyLabelParts.category : categoryFromLabel(fact.label))
  const month = isMonthly
    ? (rawFieldAt(fact, 1) ?? monthlyLabelParts.month ?? monthFromFieldPath(fact.field_path))
    : null

  const meta: FactMetaRow[] = [
    category ? { label: 'Category', value: category } : null,
    month ? { label: 'Month', value: month } : null,
    ...calculationMetaRows(fact.calculation_method),
  ].filter((row): row is FactMetaRow => row !== null)

  return { title, meta }
}

const getBalanceFactDisplay = (fact: FactRow): PresentedFactDisplay | null => {
  const title = fact.field_path ? balanceTitles.get(fact.field_path) : null
  if (!title) return null
  return { title, meta: withSource(fact, []) }
}

const getCashflowFactDisplay = (fact: FactRow): PresentedFactDisplay | null => {
  if (fact.api_endpoint !== 'ledger_sql/get_monthly_cashflow') return null
  const title = cashflowTitles.get(fact.label)
  if (!title) return null
  return { title, meta: withSource(fact, []) }
}

const getDerivedCalcFactDisplay = (fact: FactRow): PresentedFactDisplay | null => {
  if (
    fact.field_path === 'metrics.net_worth.financial_structure.liquidity_coverage_months' ||
    /^Zero-Income Emergency Coverage/i.test(fact.label)
  ) {
    return {
      title: 'Zero-income emergency coverage',
      meta: emergencyCoverageMeta(fact),
    }
  }

  if (
    fact.field_path === 'metrics.survival_runway.months' ||
    /^Net-Burn Runway/i.test(fact.label)
  ) {
    return {
      title: 'Net-burn runway',
      meta: formulaWindowMeta(fact),
    }
  }

  if (fact.field_path === 'metrics.savings_rate' || /^Savings Rate/i.test(fact.label)) {
    return {
      title: 'Savings rate',
      meta: formulaWindowMeta(fact),
    }
  }

  return null
}

const getCategoryFactDisplay = (fact: FactRow): PresentedFactDisplay | null => {
  if (
    fact.group === 'income_total' ||
    fact.field_path === 'income_breakdown.total_income' ||
    /^Total Income$/i.test(fact.label)
  ) {
    return {
      title: 'Total income',
      meta: withSource(fact, calculationMetaRows(fact.calculation_method)),
    }
  }

  if (
    fact.group === 'expense_total' ||
    fact.field_path === 'expense_breakdown.total_expense' ||
    /^Total Expense$/i.test(fact.label)
  ) {
    return {
      title: 'Total expense',
      meta: withSource(fact, calculationMetaRows(fact.calculation_method)),
    }
  }

  if (
    fact.group === 'expense_category' ||
    fact.api_endpoint === 'ledger_sql/get_expenses_by_period'
  ) {
    const category = rawFieldAt(fact, 0) ?? labelMatch(fact.label, /^Expense:\s*(.+)$/i)
    if (!category) return null
    return {
      title: 'Expense total',
      meta: withSource(fact, [{ label: 'Category', value: category }]),
    }
  }

  if (fact.group === 'income_source' || fact.api_endpoint === 'ledger_sql/get_income_by_period') {
    const source = rawFieldAt(fact, 0) ?? labelMatch(fact.label, /^Income:\s*(.+)$/i)
    if (!source) return null
    return {
      title: 'Income total',
      meta: withSource(fact, [{ label: 'Income source', value: source }]),
    }
  }

  return null
}

const shareTargetFromCalculationMethod = (
  method: string | null | undefined,
  denominator: string
): string | null => {
  const trimmed = method?.trim()
  if (!trimmed) return null
  const [rawTarget] = trimmed.split(new RegExp(`\\s*/\\s*${denominator}`, 'i'))
  return nonEmpty(cleanDisplayValue(rawTarget ?? ''))
}

const sharePeriodFromCalculationMethod = (method: string | null | undefined): string | null => {
  const match = method?.match(/\(([^)]+)\)\s*$/)
  return match?.[1] ? cleanDisplayValue(match[1]) : null
}

const isIncomeShareFact = (fact: FactRow): boolean =>
  fact.group === 'income_share' ||
  (fact.field_path?.startsWith('income_breakdown.sources.') === true &&
    fact.field_path.endsWith('.share_pct')) ||
  /^Income Share(?::|$)/i.test(fact.label)

const isExpenseShareFact = (fact: FactRow): boolean =>
  fact.group === 'expense_share' ||
  (fact.field_path?.startsWith('expense_breakdown.categories.') === true &&
    fact.field_path.endsWith('.share_pct')) ||
  /^Expense Share(?::|$)/i.test(fact.label)

const getShareFactDisplay = (fact: FactRow): PresentedFactDisplay | null => {
  if (isIncomeShareFact(fact)) {
    const source =
      rawFieldAt(fact, 0) ??
      labelMatch(fact.label, /^Income Share:\s*(.+)$/i) ??
      shareTargetFromCalculationMethod(fact.calculation_method, 'total income')
    const period = sharePeriodFromCalculationMethod(fact.calculation_method)
    return {
      title: 'Income share',
      meta: withSource(fact, [
        source ? { label: 'Income source', value: source } : null,
        period ? { label: 'Period', value: period } : null,
      ]),
    }
  }

  if (isExpenseShareFact(fact)) {
    const category =
      rawFieldAt(fact, 0) ??
      labelMatch(fact.label, /^Expense Share:\s*(.+)$/i) ??
      shareTargetFromCalculationMethod(fact.calculation_method, 'total expense')
    const period = sharePeriodFromCalculationMethod(fact.calculation_method)
    return {
      title: 'Expense share',
      meta: withSource(fact, [
        category ? { label: 'Category', value: category } : null,
        period ? { label: 'Period', value: period } : null,
      ]),
    }
  }

  return null
}

const isLedgerRecentSpendingFact = (fact: FactRow): boolean =>
  fact.tool_name === 'ledger_recent_spending_read' ||
  fact.api_endpoint === 'GET /transactions/recent-spending'

const isRecentSpendingSummaryFact = (fact: FactRow): boolean =>
  fact.group === 'recent_spending_summary' ||
  metadataString(fact, 'metric_type') === 'recent_spending_total' ||
  Boolean(fact.field_path?.startsWith('currency_totals.'))

const isRecentSpendingItemFact = (fact: FactRow): boolean =>
  fact.group === 'recent_spending_items' || Boolean(fact.field_path?.startsWith('items.'))

const recentSpendingPeriodFromFact = (fact: FactRow): string | null => {
  const start = metadataString(fact, 'period_start_date')
  const end = metadataString(fact, 'period_end_date')
  if (start && end) return start === end ? start : `${start} to ${end}`
  if (start) return `From ${start}`
  if (end) return `Through ${end}`

  const mode = metadataString(fact, 'period_mode')
  if (mode === 'this_week') return 'This week'
  if (mode === 'recent') return 'Recent transactions'
  return null
}

const getRecentSpendingFactDisplay = (fact: FactRow): PresentedFactDisplay | null => {
  if (!isLedgerRecentSpendingFact(fact)) return null

  if (isRecentSpendingSummaryFact(fact)) {
    const period = recentSpendingPeriodFromFact(fact)
    const transactionCount = metadataDisplayValue(fact, 'transaction_count')
    const query = metadataString(fact, 'match_query')

    return {
      title: 'Recent spending total',
      meta: withSource(fact, [
        period ? { label: 'Period', value: period } : null,
        transactionCount ? { label: 'Transactions', value: transactionCount } : null,
        query ? { label: 'Query', value: query } : null,
      ]),
    }
  }

  if (!isRecentSpendingItemFact(fact)) {
    return {
      title: 'Transaction',
      meta: withSource(fact, []),
    }
  }

  const transactionType = metadataString(fact, 'transaction_type')
  const title =
    transactionType === 'income'
      ? 'Income transaction'
      : transactionType === 'transfer'
        ? 'Transfer transaction'
        : 'Expense transaction'

  const description = metadataString(fact, 'transaction_description')
  const category = metadataString(fact, 'category')
  const account = metadataString(fact, 'account_name')
  const date = metadataString(fact, 'transaction_date')

  return {
    title,
    meta: withSource(fact, [
      description ? { label: 'Description', value: description } : null,
      category ? { label: 'Category', value: category } : null,
      account ? { label: 'Account', value: account } : null,
      date ? { label: 'Date', value: date } : null,
    ]),
  }
}

const getAccountFactDisplay = (fact: FactRow): PresentedFactDisplay | null => {
  if (
    fact.tool_name !== 'ledger_accounts_read' &&
    fact.api_endpoint !== 'GET /accounts/read-summary'
  ) {
    return null
  }

  const accountBalance = labelMatch(fact.label, /^(.+) account balance$/i)
  if (accountBalance) {
    return {
      title: 'Account balance',
      meta: withSource(fact, [{ label: 'Account', value: accountBalance }]),
    }
  }

  const cardAmountDue = labelMatch(fact.label, /^(.+) card amount due$/i)
  if (cardAmountDue) {
    return {
      title: 'Card amount due',
      meta: withSource(fact, [{ label: 'Account', value: cardAmountDue }]),
    }
  }

  return null
}

export const getPresentedFactDisplay = (fact: FactRow): PresentedFactDisplay | null =>
  getBudgetFactDisplay(fact) ??
  getBalanceFactDisplay(fact) ??
  getCashflowFactDisplay(fact) ??
  getDerivedCalcFactDisplay(fact) ??
  getRecentSpendingFactDisplay(fact) ??
  getCategoryFactDisplay(fact) ??
  getShareFactDisplay(fact) ??
  getAccountFactDisplay(fact)
