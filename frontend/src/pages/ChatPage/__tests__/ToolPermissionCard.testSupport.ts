import { vi } from 'vitest'

import {
  TOOL_PERMISSION_ACCOUNTS_DATA,
  TOOL_PERMISSION_BUSINESS_TAGS_PAYLOAD,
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

const businessTagsMocks = vi.hoisted(() => ({
  useTransactionBusinessTags: vi.fn(),
}))

vi.mock('@/components/transactions/api', () => ({
  useTransactionAccounts: transactionApiMocks.useTransactionAccounts,
}))

vi.mock('@/shared/api', () => ({
  useListCategoriesCategoriesGet: sharedApiMocks.useListCategoriesCategoriesGet,
}))

vi.mock('@/components/transactions/useTransactionBusinessTags', async (original) => ({
  ...(await original<typeof import('@/components/transactions/useTransactionBusinessTags')>()),
  useTransactionBusinessTags: businessTagsMocks.useTransactionBusinessTags,
  resolveBusinessTagOptions: (payload?: { tags?: Array<{ tag: string }> }) => {
    const apiTags = payload?.tags?.map((entry) => entry.tag).filter(Boolean) ?? []
    return Array.from(new Set(['固定支出', '日常开支', '意外支出', ...apiTags]))
  },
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
  businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
    data: TOOL_PERMISSION_BUSINESS_TAGS_PAYLOAD,
    isLoading: false,
  })
}
