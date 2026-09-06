import {
  DecoratorNode,
  type EditorConfig,
  type LexicalNode,
  type NodeKey,
  type SerializedLexicalNode,
} from 'lexical'
import type { JSX } from 'react'
import { ChatMentionPill } from './ChatMentionPill'
import type { ChatMention } from './types'

export type SerializedAccountMentionNode = SerializedLexicalNode & {
  mention: ChatMention
}

export class AccountMentionNode extends DecoratorNode<JSX.Element> {
  __mention: ChatMention

  static getType(): string {
    return 'account-mention'
  }

  static clone(node: AccountMentionNode): AccountMentionNode {
    return new AccountMentionNode(node.__mention, node.__key)
  }

  static importJSON(serializedNode: SerializedAccountMentionNode): AccountMentionNode {
    return new AccountMentionNode(serializedNode.mention)
  }

  constructor(mention: ChatMention, key?: NodeKey) {
    super(key)
    this.__mention = mention
  }

  exportJSON(): SerializedAccountMentionNode {
    return {
      ...super.exportJSON(),
      mention: this.__mention,
      type: 'account-mention',
      version: 1,
    }
  }

  createDOM(_config: EditorConfig): HTMLElement {
    const span = document.createElement('span')
    const isAccount = this.__mention.type === 'account'
    span.className = 'inline-flex items-center align-bottom'
    // CSS middle aligns to the font's x-height, not the text line center.
    // Give accounts and plugins the same line box so adjacent mentions
    // share a center regardless of their different visible heights.
    span.style.height = '1lh'
    if (isAccount) {
      // Keep the native caret outside the chip's border/shadow without
      // inserting whitespace or changing the serialized mention content.
      span.style.marginInline = '0.25em'
    }
    // The app-level compact typography selector targets every span/button.
    // Preserve the editor's exact body font instead of letting a decorator
    // silently reset tracking, numeric features, or line metrics.
    span.style.font = 'inherit'
    span.style.letterSpacing = 'inherit'
    return span
  }

  updateDOM(): false {
    return false
  }

  getTextContent(): string {
    return `@${this.__mention.label_snapshot}`
  }

  isInline(): true {
    return true
  }

  isIsolated(): true {
    return true
  }

  isKeyboardSelectable(): true {
    return true
  }

  getMention(): ChatMention {
    return this.__mention
  }

  decorate(): JSX.Element {
    return <ChatMentionPill mention={this.__mention} />
  }
}

// Lexical helper naming convention uses a `$` prefix for node factory/type guards.
// biome-ignore lint/style/useNamingConvention: Match Lexical helper naming.
export function $createAccountMentionNode(mention: ChatMention): AccountMentionNode {
  return new AccountMentionNode(mention)
}

// biome-ignore lint/style/useNamingConvention: Match Lexical helper naming.
export function $isAccountMentionNode(
  node: LexicalNode | null | undefined
): node is AccountMentionNode {
  return node instanceof AccountMentionNode
}
