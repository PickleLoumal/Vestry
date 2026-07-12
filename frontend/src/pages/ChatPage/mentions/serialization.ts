import { $getRoot, $isElementNode, $isLineBreakNode, $isTextNode, type LexicalNode } from 'lexical'
import { $isAccountMentionNode } from './AccountMentionNode'
import type { ChatMention } from './types'

export interface SerializedChatComposer {
  query: string
  mentions: ChatMention[]
}

function walkNode(node: LexicalNode, out: SerializedChatComposer) {
  if ($isTextNode(node)) {
    out.query += node.getTextContent()
    return
  }
  if ($isLineBreakNode(node)) {
    out.query += '\n'
    return
  }
  if ($isAccountMentionNode(node)) {
    const mention = node.getMention()
    out.query += `@${mention.label_snapshot}`
    out.mentions.push(mention)
    return
  }
  if ($isElementNode(node)) {
    const children = node.getChildren()
    children.forEach((child, index) => {
      if (index > 0 && node.getType() === 'root') {
        out.query += '\n'
      }
      walkNode(child, out)
    })
  }
}

export function serializeCurrentEditor(): SerializedChatComposer {
  const out: SerializedChatComposer = { query: '', mentions: [] }
  walkNode($getRoot(), out)
  return { query: out.query.trim(), mentions: out.mentions }
}
