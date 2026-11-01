import type { Root } from 'mdast'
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

export type ParsedMarkdownBlock = { markdown: string; tree: Root }

/** Keep block-local offsets so streaming animation identities remain stable. */
const rebaseOffsets = (
  node: {
    position?: { start: { offset?: number }; end: { offset?: number } }
    children?: unknown[]
  },
  offset: number
): void => {
  if (node.position) {
    if (node.position.start.offset !== undefined) node.position.start.offset -= offset
    if (node.position.end.offset !== undefined) node.position.end.offset -= offset
  }
  for (const child of node.children ?? []) rebaseOffsets(child as typeof node, offset)
}

/** CommonMark definitions have document scope; otherwise each owned block can
 * render independently without reparsing its source or caching a global tree. */
export const splitStreamingMarkdown = (
  markdown: string
): { completed: ParsedMarkdownBlock[]; pending: ParsedMarkdownBlock | null } => {
  const tree = answerMarkdownParser.parse(markdown)
  if (
    tree.children.some((node) => node.type === 'definition' || node.type === 'footnoteDefinition')
  ) {
    return { completed: [], pending: { markdown, tree } }
  }
  const blocks = tree.children.map((node) => {
    const offset = node.position?.start.offset ?? 0
    const source = markdown.slice(offset, node.position?.end.offset)
    rebaseOffsets(node, offset)
    return { markdown: source, tree: { type: 'root', children: [node] } as Root }
  })
  return { completed: blocks.slice(0, -1), pending: blocks.at(-1) ?? null }
}

/** ReactMarkdown still owns remark/rehype/display transforms. Its parser stage
 * takes the already parsed tree; clone only because downstream plugins mutate. */
export const remarkParsedAnswer: Plugin<[Root], string, Root> = function (tree) {
  this.parser = () => structuredClone(tree)
}

export const LIVE_EVIDENCE_MARKER = /\[(fact|value|cite):([^\]\n]+)\]/gi
