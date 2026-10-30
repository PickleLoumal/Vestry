import {
  answerMarkdownParser,
  answerMarkdownPlugins,
  splitStreamingMarkdown,
} from '@/components/widgets/answerMarkdown'
import type { Root } from 'mdast'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import remarkParse from 'remark-parse'
import { unified } from 'unified'
import { describe, expect, it } from 'vitest'
import cjkCases from '../../../../../tests/attribution/fixtures/cjk_emphasis.json'

const original = unified().use(remarkParse).use(remarkGfm).use(remarkMath)

describe('shared answer Markdown parser', () => {
  it.each(cjkCases.slice(0, 2))(
    'keeps bold when streaming continues: $name',
    ({ markdown, strong }) => {
      const closingEnd = markdown.indexOf('**', 2) + 2
      for (let end = closingEnd; end <= markdown.length; end++) {
        const prefix = markdown.slice(0, end)
        // Exercise the cached pending-block tree as well as ordinary parsing.
        expect(splitStreamingMarkdown(prefix).pending).toBe(prefix)
        const tree = answerMarkdownParser.parse(prefix)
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
