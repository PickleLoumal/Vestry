import type { Nodes, Root, RootContent } from 'mdast'
import remarkCjkFriendly from 'remark-cjk-friendly/parseOnly'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import remarkParse from 'remark-parse'
import { type Plugin, unified } from 'unified'

/** One parser owns the answer dialect; display transforms consume its tree. */
export const answerMarkdownPlugins = [remarkParse, remarkGfm, remarkMath, remarkCjkFriendly]
export const markdownPlugins = [remarkParse, remarkGfm, remarkCjkFriendly]
export const answerMarkdownParser = unified()
  .use(remarkParse)
  .use(remarkGfm)
  .use(remarkMath)
  .use(remarkCjkFriendly)

export type ParsedMarkdownBlock = { start: number; markdown: string; tree: Root }

type Checkpoint = { offset: number; line: number; blockCount: number }

export type ParsedStreamingMarkdown = {
  markdown: string
  completed: ParsedMarkdownBlock[]
  pending: ParsedMarkdownBlock | null
  checkpoint: Checkpoint | null
  documentScoped?: boolean
}

/** Animation offsets are block-local; source line numbers stay document-relative. */
const rebasePosition = (node: Nodes, offset: number, precedingLines: number): void => {
  if (node.position) {
    if (node.position.start.offset !== undefined) node.position.start.offset -= offset
    if (node.position.end.offset !== undefined) node.position.end.offset -= offset
    node.position.start.line += precedingLines
    node.position.end.line += precedingLines
  }
  if ('children' in node) {
    for (const child of node.children) rebasePosition(child, offset, precedingLines)
  }
}

const hasDefinition = (node: Nodes): boolean =>
  node.type === 'definition' ||
  node.type === 'footnoteDefinition' ||
  ('children' in node && node.children.some(hasDefinition))

const createMarkdownBlock = (
  node: RootContent,
  markdown: string,
  sourceOffset: number,
  precedingLines: number
): ParsedMarkdownBlock => {
  const offset = node.position?.start.offset ?? 0
  const start = sourceOffset + offset
  const end = node.position?.end.offset
  const source = markdown.slice(start, end === undefined ? markdown.length : sourceOffset + end)
  rebasePosition(node, offset, precedingLines)
  return { start, markdown: source, tree: { type: 'root', children: [node] } }
}

// These leaf blocks end at a blank line. Lists and indented code can continue
// across the same separator and stay in the tail until a later boundary.
const checkpointLine = (
  node: Nodes,
  next: Nodes | undefined,
  markdown: string,
  sourceOffset: number
): number | undefined => {
  const end = node.position?.end
  const start = next?.position?.start
  if (end?.offset === undefined || start?.offset === undefined || start.line <= end.line + 1) return
  switch (node.type) {
    case 'paragraph':
    case 'heading':
    case 'thematicBreak':
    case 'table':
      if (
        /^[ \t\r\n]*$/.test(markdown.slice(sourceOffset + end.offset, sourceOffset + start.offset))
      ) {
        return end.line
      }
  }
}

// GFM parses each table row independently under its header. Once a row's
// newline has arrived, later pipe-prefixed rows can only affect the tail.
// For other continuations let the ordinary block parser establish the boundary.
function extendOpenTable(markdown: string, previous: ParsedStreamingMarkdown): ParsedStreamingMarkdown | null {
  const block = previous.pending
  const table = block?.tree.children[0]
  if (!block || previous.documentScoped || table?.type !== 'table' || table.children.length < 3 ||
      table.position?.start.column !== 1) return null
  const first = table.children[1].position?.start
  const last = table.children.at(-1)?.position?.start
  if (first?.column !== 1 || last?.column !== 1 || first.offset == null || last.offset == null) return null
  const tail = markdown.slice(block.start + last.offset)
  if (!/^\|[^\r\n]*(?:\n\|[^\r\n]*)*\n?$/u.test(tail)) return null

  const parsed = answerMarkdownParser.parse(block.markdown.slice(0, first.offset) + tail)
  const continuation = parsed.children[0]
  if (parsed.children.length !== 1 || continuation?.type !== 'table') return null
  const rows = continuation.children.slice(1)
  const start = rows[0]?.position?.start
  if (start?.offset == null) return null
  const offset = start.offset - last.offset
  const lineShift = last.line - start.line
  for (const row of rows) rebasePosition(row, offset, lineShift)
  const end = rows.at(-1)?.position?.end
  if (end?.offset == null) return null
  const extended = {
    ...table,
    children: [...table.children.slice(0, -1), ...rows],
    position: { start: table.position.start, end },
  }
  return {
    ...previous,
    markdown,
    pending: {
      start: block.start,
      markdown: markdown.slice(block.start, block.start + end.offset),
      tree: { type: 'root', children: [extended] },
    },
  }
}

/** Only reuse a checkpoint on an exact append. The same parser owns all block
 * boundaries, including incomplete tables, containers and document definitions. */
export const splitStreamingMarkdown = (
  markdown: string,
  previous?: ParsedStreamingMarkdown
): ParsedStreamingMarkdown => {
  if (previous?.markdown === markdown) return previous
  const append = previous && markdown.startsWith(previous.markdown) ? previous : undefined
  if (append) {
    const extended = extendOpenTable(markdown, append)
    if (extended) return extended
  }
  let checkpoint = append?.checkpoint ?? null
  const tail = markdown.slice(checkpoint?.offset ?? 0)
  const tree = answerMarkdownParser.parse(tail)
  if (hasDefinition(tree)) {
    // A definition anywhere, even inside a quote or list, can resolve text in
    // the already visible prefix. Let the whole document own those references.
    return {
      markdown,
      completed: [],
      pending: {
        start: 0,
        markdown,
        tree: checkpoint ? answerMarkdownParser.parse(markdown) : tree,
      },
      checkpoint: null,
      documentScoped: true,
    }
  }
  const blocks = checkpoint && previous ? previous.completed.slice(0, checkpoint.blockCount) : []
  const precedingLines = (checkpoint?.line ?? 1) - 1
  // remark strips an initial BOM before assigning offsets.
  const sourceOffset = (checkpoint?.offset ?? 0) + Number(tail.startsWith('\uFEFF'))
  for (const [index, node] of tree.children.entries()) {
    const line = checkpointLine(node, tree.children[index + 1], markdown, sourceOffset)
    const block = createMarkdownBlock(node, markdown, sourceOffset, precedingLines)
    blocks.push(block)
    if (line !== undefined) {
      // Start *before* the blank separator, preserving indentation and line
      // endings for the first uncommitted block.
      checkpoint = {
        offset: block.start + block.markdown.length,
        line: precedingLines + line,
        blockCount: blocks.length,
      }
    }
  }
  const pending = blocks.pop() ?? null
  return { markdown, completed: blocks, pending, checkpoint }
}

/** ReactMarkdown still owns remark/rehype/display transforms. Its parser stage
 * takes the already parsed tree; clone only because downstream plugins mutate. */
export const remarkParsedAnswer: Plugin<[Root], string, Root> = function (tree) {
  this.parser = () => structuredClone(tree)
}

export const LIVE_EVIDENCE_MARKER = /\[(fact|value|cite):([^\]\n]+)\]/gi
