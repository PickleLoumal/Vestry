import {
  ArrowLeft02Icon, ArrowRight02Icon, SidebarLeftIcon,
  Calendar03Icon, Coins01Icon, BalanceScaleIcon, WalletCardsIcon,
  HashtagIcon, Calculator01Icon, CreditCardIcon,
  MoreHorizontalIcon, Menu01Icon, Add01Icon, Cancel01Icon, Globe02Icon,
} from '@hugeicons/core-free-icons'
import type { IconSvgElement } from '@hugeicons/react'
import { NAVIGATION_ICON_MIGRATION } from './navigationIconMigration'
import { KPI_ICON_MIGRATION } from './kpiIconMigration'
import type { VestryIconName } from './vestryIconCatalog'

// Keep the previous artwork alongside the new IDs. Call sites can supply their
// exact original icon where the same Vestry symbol has multiple meanings.
export const CLASSIC_ICON_REGISTRY = new Map<VestryIconName, IconSvgElement>(
  [...KPI_ICON_MIGRATION, ...NAVIGATION_ICON_MIGRATION].map(([icon, name]) => [name, icon])
)
for (const [name, icon] of [
  ['wallet_horizontal_unified_stroke', WalletCardsIcon],
  ['ui_more', MoreHorizontalIcon], ['ui_menu', Menu01Icon],
  ['ui_add', Add01Icon], ['ui_close', Cancel01Icon],
  ['ui_currency', Globe02Icon],
  ['ui_back', ArrowLeft02Icon], ['ui_forward', ArrowRight02Icon],
  ['ui_sidebar_expand', SidebarLeftIcon], ['ui_sidebar_collapse', SidebarLeftIcon],
  ['calendar', Calendar03Icon], ['ui_calendar_move', Calendar03Icon],
  ['ui_calendar_move_left', Calendar03Icon], ['ui_calendar_edit', Calendar03Icon],
  ['bank_financial_fees', Coins01Icon],
  ['fin_reconciliation_candidate_c1', BalanceScaleIcon],
  ['ui_tag', HashtagIcon], ['fin_calculator_polished_r10', Calculator01Icon],
  ['fin_credit_facility_candidate_c1', CreditCardIcon],
] as [VestryIconName, IconSvgElement][]) CLASSIC_ICON_REGISTRY.set(name, icon)
