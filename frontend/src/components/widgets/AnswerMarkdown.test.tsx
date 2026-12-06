import { MemoryMarkdownRenderer } from '@/components/memory/MemoryMarkdownRenderer'
import { StreamingAgentMessage } from '@/pages/ChatPage/StreamingAgentMessage'
import { cleanup, render, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import cjkCases from '../../../../tests/attribution/fixtures/cjk_emphasis.json'
import { AnswerMarkdown } from './AnswerMarkdownView'
import { AttributedAnswerRenderer } from './AttributedAnswerRenderer'
import { answerMarkdownParser } from './answerMarkdown'

afterEach(cleanup)

it.each(cjkCases)('renders CJK emphasis consistently: $name', ({ markdown, strong, literal }) => {
  const { container } = render(
    <>
      <section data-testid="static">
        <AnswerMarkdown>{markdown}</AnswerMarkdown>
      </section>
      <section data-testid="preview">
        <AttributedAnswerRenderer
          source={{
            kind: 'preview',
            itemId: 'cjk-emphasis',
            revealOrigin: 'immediate',
            markdown,
            liveEvidence: [],
          }}
        />
      </section>
    </>
  )
  for (const surface of container.querySelectorAll('section')) {
    expect(
      Array.from(surface.querySelectorAll('strong'), (node) => node.textContent).join('')
    ).toBe(strong)
    if (literal) expect(surface.textContent).toContain(literal)
  }
})

it('keeps Memory and Chat on the same headings, list, code, and table presentation', () => {
  const markdown =
    '# Heading one\n\n## Heading two\n\n### Heading three\n\n#### Heading four\n\nParagraph **bold**.\n\n- Item\n\n> Quote\n\n| Name | Amount |\n| --- | ---: |\n| Plan | 20 |\n\n\x60\x60\x60js\nconst n = 1\n\x60\x60\x60'
  const { container } = render(
    <>
      <section data-testid="chat">
        <StreamingAgentMessage markdown={markdown} isStreaming={false} />
      </section>
      <section data-testid="memory">
        <MemoryMarkdownRenderer>{markdown}</MemoryMarkdownRenderer>
      </section>
    </>
  )
  const chat = container.querySelector('[data-testid="chat"]')!
  const memory = container.querySelector('[data-testid="memory"]')!
  for (const tag of [
    'h1',
    'h2',
    'h3',
    'h4',
    'p',
    'ul',
    'li',
    'blockquote',
    'table',
    'th',
    'td',
    'pre',
  ]) {
    expect(memory.querySelector(tag)?.className).toBe(chat.querySelector(tag)?.className)
  }
  expect(within(memory as HTMLElement).getByRole('table').parentElement).toHaveClass(
    'vestry-data-table-shell'
  )
})

it('matches the full document renderer when a late definition changes already visible text', () => {
  const lead = '## 账本\n\n[收据][bill] 与注释[^note]。'
  const table = '\n\n| 类别 | 金额 |\n| --- | ---: |\n| 交通 | 30 |'
  const definitions = '\n\n> [bill]: /receipt\n\n- [^note]: 已核对'
  const initial = lead + table
  const result = initial + definitions
  const live = render(<StreamingAgentMessage markdown={initial} paceBursts={false} />)
  expect(live.queryByRole('link', { name: '收据' })).toBeNull()
  const canonical = render(<AnswerMarkdown>{result}</AnswerMarkdown>)
  const semantics = (root: HTMLElement) =>
    Array.from(root.querySelectorAll('h2, p, a, th, td, li'), (node) => [
      node.tagName,
      node.textContent,
      node.getAttribute('href'),
    ])
  for (const isStreaming of [true, false]) {
    live.rerender(
      <StreamingAgentMessage markdown={result} paceBursts={false} isStreaming={isStreaming} />
    )
    expect(semantics(live.container)).toEqual(semantics(canonical.container))
    expect(within(live.container).getByRole('link', { name: '收据' })).toHaveAttribute(
      'href',
      '/receipt'
    )
  }
})

it('reparses the entire accepted answer when the stream completes', () => {
  const intro = '## Summary\n\nClosed paragraph.'
  const initial = `${intro}\n\nTail`
  const answer = `${initial} ends.`
  const view = render(<StreamingAgentMessage markdown={initial} paceBursts={false} />)
  const parse = vi.spyOn(answerMarkdownParser, 'parse')
  try {
    view.rerender(<StreamingAgentMessage markdown={answer} paceBursts={false} />)
    expect(parse.mock.calls.map(([source]) => source)).toEqual(['\n\nTail ends.'])
    parse.mockClear()
    view.rerender(<StreamingAgentMessage markdown={answer} isStreaming={false} />)
    expect(parse.mock.calls.map(([source]) => source)).toEqual([answer])
    expect(view.container).toHaveTextContent('Tail ends.')
  } finally {
    parse.mockRestore()
  }
})
