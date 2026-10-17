import { diffArrays, diffChars } from 'diff'
import type { Root, RootContent } from 'mdast'
import type { Plugin } from 'unified'
import { answerMarkdownParser } from '@/components/widgets/answerMarkdown'

type Node = Root | RootContent
// Positions belong to each original document, not its rendered meaning.
function signature(node: Node, includeChildren = true): string {
  return JSON.stringify(node, (key, value) =>
    key === 'position' || (!includeChildren && key === 'children') ? undefined : value
  )
}

function mark(node: Node, kind: 'added' | 'removed'): Node {
  const className = `memory-revision-${kind}`
  if (node.type === 'text') {
    return {
      type: 'strong',
      children: [node],
      data: {
        hName: kind === 'added' ? 'ins' : 'del',
        hProperties: { className },
      },
    }
  }
  return {
    ...node,
    data: {
      ...node.data,
      hProperties: { ...node.data?.hProperties, className },
    },
  } as Node
}

function mergeNode(before: Node, after: Node): Node[] {
  if (before.type === 'text' && after.type === 'text') {
    return diffChars(before.value, after.value).flatMap((part) => {
      const text = { type: 'text' as const, value: part.value }
      return [part.added ? mark(text, 'added') : part.removed ? mark(text, 'removed') : text]
    })
  }
  if (
    'children' in before &&
    'children' in after &&
    signature(before, false) === signature(after, false)
  ) {
    return [
      {
        ...after,
        children: mergeChildren(before.children as Node[], after.children as Node[]),
      } as Node,
    ]
  }
  return [mark(before, 'removed'), mark(after, 'added')]
}

function mergeChildren(before: Node[], after: Node[]): Node[] {
  const parts = diffArrays(before, after, {
    comparator: (a, b) => signature(a) === signature(b),
  })
  const result: Node[] = []
  for (let i = 0; i < parts.length; i++) {
    const part = parts[i]
    const next = parts[i + 1]
    if (part.removed && next?.added) {
      const count = Math.max(part.value.length, next.value.length)
      for (let j = 0; j < count; j++) {
        const oldNode = part.value[j]
        const newNode = next.value[j]
        if (oldNode && newNode) result.push(...mergeNode(oldNode, newNode))
        else result.push(mark((oldNode ?? newNode)!, oldNode ? 'removed' : 'added'))
      }
      i++
    } else {
      result.push(
        ...part.value.map((node) =>
          part.added ? mark(node, 'added') : part.removed ? mark(node, 'removed') : node
        )
      )
    }
  }
  return result
}

/** Diff parsed Markdown so headings, lists, links and tables remain actual Markdown. */
export const remarkMemoryRevision: Plugin<[string], Root> = (previous) => (tree) => {
  const before = answerMarkdownParser.parse(previous) as Root
  tree.children = mergeChildren(before.children, tree.children) as RootContent[]
}
