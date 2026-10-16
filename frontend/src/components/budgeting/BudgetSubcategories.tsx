import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { MoneyParts } from '@/components/common/MoneyParts'
import { InstallmentProgressRing } from '@/components/installments/InstallmentProgressRing'
import { defaultColorForName } from '@/features/categories/categoryTree'
import type { CategoryRecord } from '@/features/categories/types'
import type { BudgetPlanCategoryItem } from '@/shared/api/budgetPlan'
import { currencyMinorUnits } from '@/shared/currencyMoney'

export function BudgetSubcategories({
  category,
  currency,
  categoriesById,
}: {
  category: BudgetPlanCategoryItem
  currency: string
  categoriesById: ReadonlyMap<string, CategoryRecord>
}) {
  if (!category.subcategories?.length) return null

  return (
    <section className="mt-5" aria-label="Subcategory spending">
      <h4 className="mb-2 text-sm font-normal text-foreground">Subcategories</h4>
      <ul>
        {category.subcategories.map((child) => (
          <li
            key={child.category_id}
            className="flex items-center justify-between gap-4 py-2.5 text-[13px]"
          >
            <span className="flex min-w-0 items-center gap-2.5">
              <CategoryTreeMarker
                color={
                  categoriesById.get(child.category_id)?.color ||
                  defaultColorForName(child.category_name)
                }
              />
              <span className="truncate text-foreground" title={child.category_name}>
                {child.category_name}
              </span>
            </span>
            <span className="flex shrink-0 items-center gap-2 tabular-nums text-muted-foreground">
              <InstallmentProgressRing
                current={child.share_pct ?? 0}
                total={100}
                size={16}
                radius={6}
                strokeWidth={1.75}
                indicatorClassName="stroke-[var(--budget-forecast-blue)]"
              />
              <span aria-label={`Share of ${category.category_name} spending`}>
                {child.share_pct == null
                  ? '—'
                  : `${child.share_pct.toLocaleString('en-HK', { maximumFractionDigits: 1 })}%`}
              </span>
              <span aria-hidden>·</span>
              <MoneyParts
                amount={child.spent}
                currency={currency}
                options={{ maximumFractionDigits: currencyMinorUnits(currency) }}
              />
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}
