import {
  AiBrain01Icon,
  Alert02Icon,
  Analytics01Icon,
  ApiIcon,
  Calendar03Icon,
  Cash01Icon,
  CreditCardIcon,
  InvoiceIcon,
  Layers01Icon,
  MoneyReceive01Icon,
  MoneySend01Icon,
  RepeatIcon,
  TaskDone01Icon,
  TransactionIcon,
  Wallet01Icon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import type { IconSvgElement } from '@hugeicons/react'
import type { VestryIconName } from './vestryIconCatalog'

/** KPI semantics differ from navigation: Calendar means dates, not subscriptions. */
export const KPI_ICON_MIGRATION = new Map<IconSvgElement, VestryIconName>([
  [WalletCardsIcon, 'wallet_horizontal_unified_stroke'],
  [Wallet01Icon, 'fin_billfold'],
  [Cash01Icon, 'fin_cash_bundle'],
  [MoneyReceive01Icon, 'income_other'],
  [MoneySend01Icon, 'fin_expense'],
  [CreditCardIcon, 'fin_payment_card'],
  [Layers01Icon, 'ui_categories'],
  [TransactionIcon, 'fin_exchange'],
  [RepeatIcon, 'fin_recurring_payment'],
  [InvoiceIcon, 'fin_invoice'],
  [TaskDone01Icon, 'ui_calendar_confirm'],
  [Calendar03Icon, 'calendar'],
  [Analytics01Icon, 'fin_candlestick_polished_r10'],
  [Alert02Icon, 'ui_warning'],
  [ApiIcon, 'send'],
  [AiBrain01Icon, 'ui_brain'],
])
