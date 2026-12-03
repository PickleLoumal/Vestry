import { vi } from 'vitest'

import {
  TOOL_PERMISSION_ACCOUNTS_DATA,
  TOOL_PERMISSION_CATEGORIES,
} from '../ToolPermissionCard/fixtures'
export {
  buildBudgetPlanProposalGroup,
  buildInstallmentProposalGroup,
  buildInterleavedMixedProposalGroup,
  buildMixedProposalGroup,
  buildMultiCurrencyProposalGroup,
  buildProposalGroup,
  buildSubscriptionChangeProposalGroup,
  buildSubscriptionRefChangeProposalGroup,
} from '../ToolPermissionCard/fixtures'

if (!HTMLElement.prototype.hasPointerCapture) {
  Object.defineProperty(HTMLElement.prototype, 'hasPointerCapture', {
    configurable: true,
    value: () => false,
  })
}

const transactionApiMocks = vi.hoisted(() => ({
  useTransactionAccounts: vi.fn(),
}))

const sharedApiMocks = vi.hoisted(() => ({
  useListCategoriesCategoriesGet: vi.fn(),
}))

vi.mock('@/components/transactions/api', () => ({
  useTransactionAccounts: transactionApiMocks.useTransactionAccounts,
}))

vi.mock('@/shared/api', () => ({
  useListCategoriesCategoriesGet: sharedApiMocks.useListCategoriesCategoriesGet,
}))

export function setupToolPermissionCardMocks() {
  transactionApiMocks.useTransactionAccounts.mockImplementation((options) => {
    if (options?.enabled === false) {
      return { data: undefined }
    }
    return { data: TOOL_PERMISSION_ACCOUNTS_DATA }
  })
  sharedApiMocks.useListCategoriesCategoriesGet.mockReturnValue({
    data: {
      items: TOOL_PERMISSION_CATEGORIES,
    },
  })
}
