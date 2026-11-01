import { $createParagraphNode, $createTextNode, $getRoot, createEditor } from 'lexical'
import { describe, expect, it, vi } from 'vitest'

import { VESTRY_PLUGINS } from '@/pages/PluginsPage/catalog'
import { AccountMentionNode } from '../AccountMentionNode'
import { $insertChatMentionAtTrigger, handleMentionMenuKeyDown } from '../AccountMentionPlugin'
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
  it('uses the same line-box alignment for adjacent account, goal and budget mentions', () => {
    const editor = createEditor({
      nodes: [AccountMentionNode],
      onError: (error) => {
        throw error
      },
    })
    editor.update(
      () => {
        const mentions: ChatMention[] = [
          CASH_MENTION,
          { type: 'plugin', id: 'goal', label_snapshot: 'Goal' },
          { type: 'plugin', id: 'budget', label_snapshot: 'Budget' },
        ]
        for (const mention of mentions) {
          const dom = new AccountMentionNode(mention).createDOM({
            namespace: 'MentionAlignmentTest',
            theme: {},
          })
          expect(dom).toHaveClass('inline-flex', 'items-center', 'align-bottom')
          expect(dom.style.height).toBe('1lh')
          expect(dom.style.marginInline).toBe(mention.type === 'account' ? '0.25em' : '')
        }
      },
      { discrete: true }
    )
  })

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
        const mentionNode = paragraph
          .getChildren()
          .find((node) => node instanceof AccountMentionNode) as AccountMentionNode
        const dom = mentionNode.createDOM({ namespace: 'AccountMentionPluginTest', theme: {} })
        expect(dom).toHaveClass('items-center', 'align-bottom')
        expect(dom.style.height).toBe('1lh')
        expect(dom.style.marginInline).toBe('0.25em')
      },
      { discrete: true }
    )

    expect(serialized).toBe('Pay from @Cash before rent')
  })

  it.each([
    ['goal', 'Goal'], ['pdf', 'PDF'], ['spreadsheets', 'Spreadsheets'],
  ])('inserts %s as a typed inline mention', (pluginId, name) => {
    const editor = createEditor({
      namespace: 'PluginMentionTest',
      nodes: [AccountMentionNode],
      onError(error) {
        throw error
      },
    })
    const goal = VESTRY_PLUGINS.find((plugin) => plugin.id === pluginId)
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
      query: `Plan with @${name} next`,
      mentions: [
        {
          type: 'plugin',
          id: pluginId,
          label_snapshot: name,
        },
      ],
    })
  })
})

describe('mention keyboard ownership', () => {
  const run = (
    event: KeyboardEvent,
    candidates: { kind: 'add-files' }[] = [{ kind: 'add-files' }]
  ) => {
    const select = vi.fn()
    const dismiss = vi.fn()
    const setActiveIndex = vi.fn()
    const handled = handleMentionMenuKeyDown({
      event,
      candidates,
      activeIndex: 0,
      select,
      dismiss,
      setActiveIndex,
    })
    return { handled, select, dismiss, setActiveIndex }
  }
  it('lets IME confirmation pass without selecting or closing a mention', () => {
    for (const event of [
      new KeyboardEvent('keydown', { key: 'Enter', isComposing: true }),
      new KeyboardEvent('keydown', { key: 'Enter', keyCode: 229 }),
    ]) {
      const result = run(event)
      expect(result.handled).toBe(false)
      expect(result.select).not.toHaveBeenCalled()
    }
  })
  it('dismisses empty results with Escape without producing an invalid selection', () => {
    expect(run(new KeyboardEvent('keydown', { key: 'Escape' }), []).dismiss).toHaveBeenCalledOnce()
    const result = run(new KeyboardEvent('keydown', { key: 'ArrowDown' }), [])
    expect(result.handled).toBe(false)
    expect(result.setActiveIndex).not.toHaveBeenCalled()
  })
  it('wraps arrows and does not turn modified Enter into a mention selection', () => {
    const result = run(new KeyboardEvent('keydown', { key: 'ArrowUp' }))
    expect(result.setActiveIndex.mock.calls[0][0](0)).toBe(0)
    expect(
      run(new KeyboardEvent('keydown', { key: 'Enter', altKey: true })).select
    ).not.toHaveBeenCalled()
    expect(run(new KeyboardEvent('keydown', { key: 'Enter' })).select).toHaveBeenCalledOnce()
  })
})
