import {
  type ParsedStreamingMarkdown,
  answerMarkdownParser,
  answerMarkdownPlugins,
  remarkParsedAnswer,
  splitStreamingMarkdown,
} from '@/components/widgets/answerMarkdown'
import type { Root } from 'mdast'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import remarkParse from 'remark-parse'
import { unified } from 'unified'
import { describe, expect, it, vi } from 'vitest'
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

describe('append-only answer parsing', () => {
  it.each([
    'Heading\n---\n\n| Left | Right |\n| :--- | ---: |\n| 中文 | `a\\|b` |\n| 7 | 8 |\n\nTail',
    '| 月份 | 余额 |\n| :--- | ---: |\n| A | 1 |\n| B | 2 |\n| C | `x\\|y` |\n| D | 4 |\n\n[late]: /source',
    '- Parent\n\n  continuation\n\n  - Child\n\n    detail\n\n> quoted\n>\n> continued',
    '    indented code\n\n    belongs to the same block\n\n````js\n```\n\nouter\n````',
    '$$\nx+y\n\nz\n$$\n\n[x][late] and [^a].\n\n- [late]: /receipt\n\n> [^a]: detail',
    '\uFEFF开头\r\n\r\n  ## heading\r\n\t\r\nNext **加粗**\r\rLast',
    '<!-- multi\n\nline -->\n\n[unresolved]\n\nrepeat\n\nrepeat',
  ])('matches a fresh parse at every character of %s', (example) => {
    const text = `Introduction\n\n${example}\n\nConclusion`
    let last: ParsedStreamingMarkdown | undefined
    for (let length = 1; length <= text.length; length++) {
      const frame = text.slice(0, length)
      last = splitStreamingMarkdown(frame, last)
      expect(last).toEqual(splitStreamingMarkdown(frame))
    }
  })

  it('reuses the completed source and AST while parsing only the open table', () => {
    const prefix = '## Balance\n\nClosed **paragraph**.'
    const table = '\n\n| A | B |\n|---|---|\n|'
    const previous = splitStreamingMarkdown(prefix + table)
    const parse = vi.spyOn(answerMarkdownParser, 'parse')
    try {
      const next = splitStreamingMarkdown(`${prefix}${table} 1 | 2 |`, previous)
      expect(next.completed).toHaveLength(2)
      expect(next.completed[0]).toBe(previous.completed[0])
      expect(next.completed[1]).toBe(previous.completed[1])
      expect(parse.mock.calls.map(([input]) => input)).toEqual([`${table} 1 | 2 |`])
      expect(next.pending?.tree.children[0].type).toBe('table')
    } finally {
      parse.mockRestore()
    }
  })

  it('parses the header and mutable tail of an open table and retains finished rows', () => {
    const heading = '## Balance\n\n'
    const header = '| A | B |\n|---|---|\n'
    const rows = Array.from({ length: 72 }, (_, i) => `| ${i} | data |\n`).join('')
    const before = splitStreamingMarkdown(heading + header + rows + '| changing')
    const source = before.markdown + ' | 42 |\n| next |'
    const expected = splitStreamingMarkdown(source)
    const parse = vi.spyOn(answerMarkdownParser, 'parse')
    try {
      const next = splitStreamingMarkdown(source, before)
      expect(parse.mock.calls.map(([input]) => input)).toEqual([header + '| changing | 42 |\n| next |'])
      expect(next).toEqual(expected)
      const oldTable = before.pending!.tree.children[0]
      const table = next.pending!.tree.children[0]
      if (oldTable.type !== 'table' || table.type !== 'table') throw new Error('Expected a table')
      expect(table.children[72]).toBe(oldTable.children[72])
    } finally {
      parse.mockRestore()
    }
  })

  it.each(['> [receipt]: /source', '- [^note]: ledger note'])(
    'resolves a late nested document definition from the canonical full tree: %s',
    (definition) => {
      const prose = '[Bill][receipt] and [^note].\n\nEarlier paragraph.\n\nLatest'
      const source = `${prose}\n\n${definition}`
      const next = splitStreamingMarkdown(source, splitStreamingMarkdown(prose))
      expect(next.completed).toEqual([])
      expect(next.pending?.tree).toEqual(answerMarkdownParser.parse(source))
    }
  )

  it('discards a checkpoint on replacement, retraction and a leading byte-order mark', () => {
    let parsed = splitStreamingMarkdown('Old\n\nSecond\n\nThird')
    for (const source of [
      'New\n\nSecond\n\nThird',
      'New\n\nSecond',
      '\uFEFFNew\n\nNew',
      '\uFEFFNew\n\nNew ending',
    ]) {
      parsed = splitStreamingMarkdown(source, parsed)
      expect(parsed).toEqual(splitStreamingMarkdown(source))
      const blocks = parsed.pending ? [...parsed.completed, parsed.pending] : parsed.completed
      for (const block of blocks) {
        expect(source.slice(block.start, block.start + block.markdown.length)).toBe(block.markdown)
      }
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
