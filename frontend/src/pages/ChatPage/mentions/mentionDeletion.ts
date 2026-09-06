import {
  $getSelection,
  $isElementNode,
  $isNodeSelection,
  $isRangeSelection,
  $isTextNode,
} from 'lexical'
import { $isAccountMentionNode } from './AccountMentionNode'

/** Delete a mention and only the whitespace crossed between it and the caret. */
export function $deleteAdjacentMention(backward: boolean): boolean {
  const selection = $getSelection()
  if ($isNodeSelection(selection)) {
    let handled = false
    for (const node of selection.getNodes()) {
      if ($isAccountMentionNode(node)) {
        node.remove()
        handled = true
      }
    }
    return handled
  }
  if (!$isRangeSelection(selection) || !selection.isCollapsed()) return false

  const { anchor } = selection
  const node = anchor.getNode()
  if ($isTextNode(node)) {
    const text = node.getTextContent()
    const offset = anchor.offset
    const crossedText = backward ? text.slice(0, offset) : text.slice(offset)
    if (crossedText.trim() !== '') return false
    const target = backward ? node.getPreviousSibling() : node.getNextSibling()
    if (!$isAccountMentionNode(target)) return false

    node.spliceText(backward ? 0 : offset, crossedText.length, '')
    node.select(backward ? 0 : offset, backward ? 0 : offset)
    target.remove()
    return true
  }
  if ($isElementNode(node)) {
    const target = node.getChildAtIndex(anchor.offset - (backward ? 1 : 0))
    if ($isAccountMentionNode(target)) {
      target.remove()
      return true
    }
  }
  return false
}
