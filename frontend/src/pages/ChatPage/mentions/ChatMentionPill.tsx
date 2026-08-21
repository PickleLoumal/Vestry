import { AccountMentionPill } from './AccountMentionPill'
import { PluginMentionPill } from './PluginMentionPill'
import type { ChatMention } from './types'

export function ChatMentionPill({ mention }: { mention: ChatMention }) {
  return mention.type === 'plugin' ? (
    <PluginMentionPill mention={mention} />
  ) : (
    <AccountMentionPill mention={mention} />
  )
}
