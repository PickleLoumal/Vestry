import type { VestryPlugin } from '@/pages/PluginsPage/catalog'
import type { AccountResponse } from '@/shared/api'

export type ChatMentionType = 'account' | 'plugin'

interface ChatMentionBase {
  id: string
  label_snapshot: string
}

export interface AccountChatMention extends ChatMentionBase {
  type: 'account'
  account_type?: string | null
  currency_code?: string | null
  card_network?: string | null
  card_last4?: string | null
  is_system?: boolean
  system_purpose?: string | null
  managed_by_goal_id?: string | null
}

export interface PluginChatMention extends ChatMentionBase {
  type: 'plugin'
}

export type ChatMention = AccountChatMention | PluginChatMention

export function chatMentionsEqual(left: ChatMention[], right: ChatMention[]): boolean {
  if (left === right) return true
  if (left.length !== right.length) return false
  return left.every((mention, index) => {
    const other = right[index]
    return (
      other !== undefined &&
      mention.type === other.type &&
      mention.id === other.id &&
      mention.label_snapshot === other.label_snapshot &&
      (mention.type !== 'account' ||
        (other.type === 'account' &&
          mention.account_type === other.account_type &&
          mention.currency_code === other.currency_code &&
          mention.card_network === other.card_network &&
          mention.card_last4 === other.card_last4 &&
          mention.is_system === other.is_system &&
          mention.system_purpose === other.system_purpose &&
          mention.managed_by_goal_id === other.managed_by_goal_id))
    )
  })
}

export interface AccountPreviewTransaction {
  id: string
  transaction_type: string
  amount: number
  currency: string
  transaction_date: string
  description: string
  source_account_id?: string | null
  source_account?: string
  destination_account_id?: string | null
  destination_account?: string
}

export interface AccountPreviewResponse {
  account: AccountResponse
  recent_transactions: AccountPreviewTransaction[]
}

export function mentionFromAccount(account: AccountResponse): ChatMention {
  return {
    type: 'account',
    id: account.id,
    label_snapshot: account.name,
    account_type: account.type,
    currency_code: account.currency_code,
    card_network: account.card_network ?? null,
    card_last4: account.card_last4 ?? null,
    is_system: account.is_system ?? false,
    system_purpose: account.system_purpose ?? null,
    managed_by_goal_id: account.managed_by_goal_id ?? null,
  }
}

export function mentionFromPlugin(plugin: VestryPlugin): PluginChatMention {
  return {
    type: 'plugin',
    id: plugin.id,
    label_snapshot: plugin.name,
  }
}

export function chatMentionPath(mention: ChatMention): string {
  return `${mention.type}://${mention.id}`
}

export function chatMentionFromPath(name: string, path: string): ChatMention | null {
  if (path.startsWith('account://')) {
    return {
      type: 'account',
      id: path.slice('account://'.length),
      label_snapshot: name,
    }
  }
  if (path.startsWith('plugin://')) {
    return {
      type: 'plugin',
      id: path.slice('plugin://'.length),
      label_snapshot: name,
    }
  }
  return null
}
