import { MemoryMarkdownRenderer } from '@/components/memory/MemoryMarkdownRenderer'
import { StreamingAgentMessage } from '@/pages/ChatPage/StreamingAgentMessage'
import { cleanup, render, within } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import cjkCases from '../../../../tests/attribution/fixtures/cjk_emphasis.json'
import { AnswerMarkdown } from './AnswerMarkdownView'
import { AttributedAnswerRenderer } from './AttributedAnswerRenderer'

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
