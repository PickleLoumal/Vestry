import { $createParagraphNode, $createTextNode, $getRoot, createEditor } from 'lexical'
import { describe, expect, it, vi } from 'vitest'

import { $insertAccountMentionAtTrigger } from '../AccountMentionPlugin'
import { AccountMentionNode } from '../AccountMentionNode'
import { serializeCurrentEditor } from '../serialization'
import type { ChatMention } from '../types'

vi.mock('@/shared/api', () => ({
  useListAccountsAccountsGet: () => ({ data: { data: [] } }),
}))

const CASH_MENTION = JSON.parse(`{
  "type": "account",
  "id": "cash-account",
  "label_snapshot": "Cash",
  "account_type": "asset",
  "subtype": "cash",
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

        $insertAccountMentionAtTrigger(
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
})
