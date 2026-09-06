import {
  $createParagraphNode,
  $createTextNode,
  $getRoot,
  $getSelection,
  $isRangeSelection,
  createEditor,
} from 'lexical'
import { describe, expect, it } from 'vitest'
import { $createAccountMentionNode, AccountMentionNode } from '../AccountMentionNode'
import { $deleteAdjacentMention } from '../mentionDeletion'

describe('mention deletion', () => {
  it.each([
    { backward: true, before: '测试中', after: '   ', offset: 3, expected: '测试中', caret: 3 },
    {
      backward: true,
      before: '测试中',
      after: '   next',
      offset: 3,
      expected: '测试中next',
      caret: 3,
    },
    {
      backward: true,
      before: 'keep ',
      after: '  next',
      offset: 1,
      expected: 'keep  next',
      caret: 5,
    },
    {
      backward: false,
      before: 'text   ',
      after: ' next',
      offset: 4,
      expected: 'text next',
      caret: 4,
    },
  ])('consumes only crossed whitespace: $backward / $before / $after', (testCase) => {
    const editor = createEditor({
      nodes: [AccountMentionNode],
      onError: (error) => {
        throw error
      },
    })
    editor.update(
      () => {
        const paragraph = $createParagraphNode()
        const before = $createTextNode(testCase.before)
        const after = $createTextNode(testCase.after)
        paragraph.append(
          before,
          $createAccountMentionNode({
            type: 'account',
            id: 'cash',
            label_snapshot: 'Cash',
            account_type: 'asset',
            currency_code: 'HKD',
          }),
          after
        )
        $getRoot().append(paragraph)
        ;(testCase.backward ? after : before).select(testCase.offset, testCase.offset)
        expect($deleteAdjacentMention(testCase.backward)).toBe(true)
      },
      { discrete: true }
    )
    editor.getEditorState().read(() => {
      expect($getRoot().getTextContent()).toBe(testCase.expected)
      expect($getRoot().getFirstChildOrThrow().getTextContent()).not.toContain('@Cash')
      const selection = $getSelection()
      expect($isRangeSelection(selection)).toBe(true)
      if ($isRangeSelection(selection)) {
        expect(selection.isCollapsed()).toBe(true)
        expect(selection.anchor.offset).toBe(testCase.caret)
      }
    })
  })

  it.each([true, false])('leaves ordinary text deletion to Lexical (backward=%s)', (backward) => {
    const editor = createEditor({
      nodes: [AccountMentionNode],
      onError: (error) => {
        throw error
      },
    })
    editor.update(
      () => {
        const paragraph = $createParagraphNode()
        const text = $createTextNode('text')
        const mention = $createAccountMentionNode({
          type: 'account',
          id: 'cash',
          label_snapshot: 'Cash',
          account_type: 'asset',
          currency_code: 'HKD',
        })
        paragraph.append(...(backward ? [mention, text] : [text, mention]))
        $getRoot().append(paragraph)
        text.select(2, 2)
        expect($deleteAdjacentMention(backward)).toBe(false)
        expect(mention.isAttached()).toBe(true)
        expect(text.getTextContent()).toBe('text')
      },
      { discrete: true }
    )
  })
})
