import type { Root } from 'mdast'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import remarkParse from 'remark-parse'
import { unified } from 'unified'
import { describe, expect, it, vi } from 'vitest'
import {
  answerMarkdownParser,
  answerMarkdownPlugins,
  splitStreamingMarkdown,
  remarkParsedAnswer,
} from '@/components/widgets/answerMarkdown'
import cjkCases from '../../../../../tests/attribution/fixtures/cjk_emphasis.json'

const original = unified().use(remarkParse).use(remarkGfm).use(remarkMath)

describe('shared answer Markdown parser', () => {
  it.each(cjkCases.slice(0, 2))(
    'keeps bold when streaming continues: $name',
    ({ markdown, strong }) => {
      const closingEnd = markdown.indexOf('**', 2) + 2
      for (let end = closingEnd; end <= markdown.length; end++) {
        const prefix = markdown.slice(0, end)
        // The streaming block owns both the original source and its parsed tree.
        const pending = splitStreamingMarkdown(prefix).pending!
        expect(pending.markdown).toBe(prefix)
        const tree = answerMarkdownParser.parse(prefix)
        expect(pending.tree.children).toEqual(tree.children)
        expect(tree.children[0]).toMatchObject({
          type: 'paragraph',
          children: [
            { type: 'strong', children: [{ type: 'text', value: strong }] },
            ...(end > closingEnd
              ? [{ type: 'text', value: prefix.slice(closingEnd).trimEnd() }]
              : []),
          ],
        })
        expect(tree.children[0].position?.end.offset).toBe(prefix.length)
      }
    }
  )

  it.each([
    'Plain 中文 e\u0301 👨',
    '- Parent\n\n  continuation\n\n  - Child',
    '````js\n```\n\ninside\n````',
    '[Guide][docs]\n\n[docs]: https://example.com',
    'Footnote[^a].\n\n[^a]: body',
    '| a | b |\n|---|---|\n| 1 | 2 |',
    '$x^2$\n\n$$\ny=2\n$$',
    '<script>alert(1)</script>\n\n[bad](javascript:alert(1))',
    'Amount [value:v1] cite [cite:v1] and partial [value:v',
  ])('preserves the complete original dialect for %s', (markdown) => {
    const expected = original.parse(markdown)
    expect(answerMarkdownParser.parse(markdown)).toEqual(expected)
    expect(unified().use(remarkParse).use(answerMarkdownPlugins).parse(markdown)).toEqual(expected)
  })

  it('returns independent trees before mutable display transforms', () => {
    const markdown = '[Guide][docs]\n\n[docs]: https://example.com'
    splitStreamingMarkdown(markdown)
    const first: Root = answerMarkdownParser.parse(markdown)
    const second = answerMarkdownParser.parse(markdown)
    expect(first).not.toBe(second)
    expect(first.children[0]).not.toBe(second.children[0])
    first.children.length = 0
    expect(answerMarkdownParser.parse(markdown)).toEqual(original.parse(markdown))
    const display = unified()
      .use(remarkParse)
      .use(answerMarkdownPlugins)
      .use(() => (tree: Root) => {
        tree.children.length = 0
      })
    expect(display.runSync(display.parse(markdown)).children).toHaveLength(0)
    expect(answerMarkdownParser.parse(markdown)).toEqual(original.parse(markdown))
  })

  it('separates exact raw, prepared and rewritten inputs', () => {
    for (const markdown of ['Amount [value:v', 'Amount ', 'Replacement', 'Amount [value:v']) {
      expect(answerMarkdownParser.parse(markdown)).toEqual(original.parse(markdown))
    }
  })
})

it('renders each owned block tree without parsing Markdown a second time', () => {
  const parser = vi.spyOn(answerMarkdownParser, 'parse')
  const blocks = splitStreamingMarkdown('First **bold**.\n\nSecond $x^2$.')
  const parsed = [...blocks.completed, blocks.pending!]
  for (const block of parsed) {
    const processor = unified().use(remarkParsedAnswer, block.tree)
    const tree = processor.parse('This source must never be parsed')
    expect(tree).toEqual(block.tree)
    expect(tree).not.toBe(block.tree)
    tree.children.length = 0
    expect(block.tree.children).toHaveLength(1)
  }
  expect(parser).toHaveBeenCalledTimes(1)
  parser.mockRestore()
})
