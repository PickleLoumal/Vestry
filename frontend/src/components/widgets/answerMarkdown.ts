import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import remarkParse from 'remark-parse'
import { unified } from 'unified'

/** Shared dialect for answer previews and streaming activity text. */
export const answerMarkdownPlugins = [remarkGfm, remarkMath]
export const answerMarkdownParser = unified().use(remarkParse).use(answerMarkdownPlugins)

export const LIVE_EVIDENCE_MARKER = /\[(value|cite):([^\]\n]+)\]/gi
