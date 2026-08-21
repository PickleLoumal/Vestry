import { $createParagraphNode, $createTextNode, $getRoot, createEditor } from 'lexical'
import { describe, expect, it, vi } from 'vitest'

import { VESTRY_PLUGINS } from '@/pages/PluginsPage/catalog'
import { AccountMentionNode } from '../AccountMentionNode'
import { $insertChatMentionAtTrigger } from '../AccountMentionPlugin'
import { serializeCurrentEditor } from '../serialization'
import { type ChatMention, mentionFromPlugin } from '../types'

vi.mock('@/shared/api', () => ({
  useListAccountsAccountsGet: () => ({ data: { data: [] } }),
}))

const CASH_MENTION = JSON.parse(`{
  "type": "account",
  "id": "cash-account",
  "label_snapshot": "Cash",
  "account_type": "asset",
  "currency_code": "HKD"
}`) as ChatMention

describe('AccountMentionPlugin', () => {
  it('inserts a selected mention at the trigger offset inside existing text', () => {
    const editor = createEditor({
      namespace: 'AccountMentionPluginTest',
      nodes: [AccountMentionNode],
      onError(error) {
        throw error
      },
    })

    let serialized = ''

    editor.update(
      () => {
        const root = $getRoot()
        const paragraph = $createParagraphNode()
        const text = $createTextNode('Pay from @cash before rent')
        paragraph.append(text)
        root.append(paragraph)

        $insertChatMentionAtTrigger(
          {
            nodeKey: text.getKey(),
            startOffset: 'Pay from '.length,
            endOffset: 'Pay from @cash'.length,
            query: 'cash',
          },
          CASH_MENTION
        )

        serialized = serializeCurrentEditor().query
      },
      { discrete: true }
    )

    expect(serialized).toBe('Pay from @Cash before rent')
  })

  it('inserts a plugin as the same inline lexical mention used by body text', () => {
    const editor = createEditor({
      namespace: 'PluginMentionTest',
      nodes: [AccountMentionNode],
      onError(error) {
        throw error
      },
    })
    const goal = VESTRY_PLUGINS.find((plugin) => plugin.id === 'goal')
    expect(goal).toBeDefined()
    let serialized: ReturnType<typeof serializeCurrentEditor> | undefined

    editor.update(
      () => {
        const root = $getRoot()
        const paragraph = $createParagraphNode()
        const text = $createTextNode('Plan with @go next')
        paragraph.append(text)
        root.append(paragraph)

        $insertChatMentionAtTrigger(
          {
            nodeKey: text.getKey(),
            startOffset: 'Plan with '.length,
            endOffset: 'Plan with @go'.length,
            query: 'go',
          },
          mentionFromPlugin(goal!)
        )

        serialized = serializeCurrentEditor()
      },
      { discrete: true }
    )

    expect(serialized).toEqual({
      query: 'Plan with @Goal next',
      mentions: [
        {
          type: 'plugin',
          id: 'goal',
          label_snapshot: 'Goal',
        },
      ],
    })
  })
})
