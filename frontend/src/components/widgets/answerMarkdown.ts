import type { Root } from 'mdast'
import remarkCjkFriendly from 'remark-cjk-friendly/parseOnly'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import remarkParse from 'remark-parse'
import { type Plugin, unified } from 'unified'

/** The fixed answer dialect is owned here, before any display transforms run. */
const baseMarkdownParser = unified()
  .use(remarkParse)
  .use(remarkGfm)
const markdownDialectParser = baseMarkdownParser().use(remarkCjkFriendly)
const answerDialectParser = baseMarkdownParser().use(remarkMath).use(remarkCjkFriendly)
const MAX_CACHED_MARKDOWN_LENGTH = 1_000_000
let lastParsed: { markdown: string; tree: Root } | undefined

const parseAnswerMarkdown = (markdown: string): Root => {
  if (lastParsed?.markdown === markdown) return structuredClone(lastParsed.tree)
  lastParsed = undefined
  return answerDialectParser.parse(markdown)
}

/** Let CommonMark determine block boundaries, including nested lists and fences.
 * Reference definitions have document scope, so those documents stay together. */
export const splitStreamingMarkdown = (
  markdown: string
): { completed: string[]; pending: string | null } => {
  const tree = answerDialectParser.parse(markdown)
  const hasDefinitions = tree.children.some(
    (node) => node.type === 'definition' || node.type === 'footnoteDefinition'
  )
  const blocks = hasDefinitions
    ? []
    : tree.children.map((node) =>
        markdown.slice(node.position?.start.offset, node.position?.end.offset)
      )
  const result = hasDefinitions
    ? { completed: [], pending: markdown || null }
    : { completed: blocks.slice(0, -1), pending: blocks.at(-1) || null }
  // Only retain a tree that the following Markdown render can consume verbatim.
  // Multi-block projections and ordinary parse misses use native parsing without
  // keeping or cloning a whole prefix that the tail renderer cannot reuse.
  lastParsed =
    result.pending === markdown && markdown.length <= MAX_CACHED_MARKDOWN_LENGTH
      ? { markdown, tree }
      : undefined
  return result
}

/** Share this fixed parser with ReactMarkdown without bypassing its transforms. */
const remarkAnswerMarkdownParser: Plugin<[], string, Root> = function () {
  this.parser = parseAnswerMarkdown
}

export const answerMarkdownPlugins = [remarkAnswerMarkdownParser]
const remarkMarkdownParser: Plugin<[], string, Root> = function () {
  this.parser = markdown => markdownDialectParser.parse(markdown)
}
export const markdownPlugins = [remarkMarkdownParser]
export const answerMarkdownParser = unified().use(remarkAnswerMarkdownParser)

export const LIVE_EVIDENCE_MARKER = /\[(value|cite):([^\]\n]+)\]/gi
