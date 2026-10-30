import { answerPresentation } from '@/components/widgets/answerPresentation'
import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { StreamingAgentMessage, splitStreamingMarkdown as parseBlocks } from '../StreamingAgentMessage'
const splitStreamingMarkdown = (markdown: string) => {
  const result = parseBlocks(markdown)
  return { completed: result.completed.map(block => block.markdown), pending: result.pending?.markdown ?? null }
}


describe('StreamingAgentMessage', () => {
  afterEach(() => vi.useRealTimers())

  it('uses the canonical answer typography and GFM table geometry', () => {
    const { container } = render(
      <StreamingAgentMessage
        markdown={`## 收支趋势总览

| 指标 | 近 3 个月 | 近 6 个月 |
| --- | ---: | ---: |
| 月均收入 | HKD 32,338.66/月 | HKD 36,721.72/月 |
| 储蓄率 | 1.3% | 10.9% |`}
      />
    )

    const article = container.querySelector('[data-streaming-agent-message]')
    expect(article).toHaveClass(...answerPresentation.article.split(' '))
    expect(screen.getByRole('heading', { level: 2 })).toHaveClass(
      ...answerPresentation.heading2.split(' ')
    )
    expect(screen.getByRole('table')).toHaveClass(...answerPresentation.table.split(' '))
    expect(screen.getByRole('columnheader', { name: '指标' })).toHaveClass(
      ...answerPresentation.tableHeadCell.split(' ')
    )
    expect(screen.getByRole('cell', { name: '1.3%' })).toHaveClass(
      ...answerPresentation.tableBodyCell.split(' ')
    )
    expect(screen.getByRole('table').parentElement).toHaveClass('vestry-data-table-shell')
    expect(screen.getByRole('table').parentElement?.parentElement).toHaveClass(
      ...answerPresentation.tableViewport.split(' ')
    )
  })

  it('keeps completed blocks stable while only the unfinished tail changes', () => {
    expect(splitStreamingMarkdown('First paragraph.\n\nSecond paragraph')).toEqual({
      completed: ['First paragraph.'],
      pending: 'Second paragraph',
    })
  })

  it('does not split fenced code at internal blank lines', () => {
    expect(splitStreamingMarkdown('```ts\nconst first = 1\n\nconst second = 2')).toEqual({
      completed: [],
      pending: '```ts\nconst first = 1\n\nconst second = 2',
    })
  })

  it('uses parser boundaries for nested lists, long fences and document references', () => {
    const nested = '- Parent\n\n  continuation\n\n  - Nested'
    expect(splitStreamingMarkdown(nested)).toEqual({ completed: [], pending: nested })
    const fence = '````js\n```\n\ninside\n````'
    expect(splitStreamingMarkdown(fence)).toEqual({ completed: [], pending: fence })
    const reference = '[Guide][docs]\n\n[docs]: https://example.com'
    expect(splitStreamingMarkdown(reference)).toEqual({ completed: [], pending: reference })
  })

  it('paces a provider burst instead of painting the entire appended answer in one frame', async () => {
    vi.useFakeTimers()
    const suffix = '这是一段由供应商一次性突发返回、需要逐步呈现的最终回答。'.repeat(24)
    const { container, rerender } = render(<StreamingAgentMessage markdown="开头：" />)

    rerender(<StreamingAgentMessage markdown={`开头：${suffix}`} />)

    const streamedArticle = () => container.querySelector('[data-streaming-agent-message]')
    expect(streamedArticle()).not.toHaveTextContent(`开头：${suffix}`)

    act(() => {
      vi.advanceTimersByTime(16)
    })
    const partiallyRevealed = streamedArticle()?.textContent ?? ''
    expect(partiallyRevealed.length).toBeGreaterThan('开头：'.length)
    expect(partiallyRevealed.length).toBeLessThan(`开头：${suffix}`.length)

    for (let frame = 0; frame < 120; frame += 1) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(16)
      })
    }
    expect(streamedArticle()).toHaveTextContent(`开头：${suffix}`)
  })
})

describe('StreamingAgentMessage stable text work', () => {
  afterEach(() => vi.useRealTimers())

  it('reuses short segmentation results but does not retain long changing text', () => {
    const segment = vi.spyOn(Intl.Segmenter.prototype, 'segment')
    for (const text of ['segmentation-cache-contract', 'x'.repeat(4096), 'x'.repeat(4097)]) {
      const first = render(<StreamingAgentMessage markdown={text} />)
      first.unmount()
      const before = segment.mock.calls.filter(([input]) => input === text).length
      const second = render(<StreamingAgentMessage markdown={text} />)
      expect(segment.mock.calls.filter(([input]) => input === text).length - before).toBe(
        text.length <= 4096 ? 0 : 1
      )
      second.unmount()
    }
  })

  it('keeps existing span identity and settled animation while revealing appended words', () => {
    vi.useFakeTimers()
    const view = render(<StreamingAgentMessage markdown="Existing words" />)
    const first = view.container.querySelector('[data-markdown-segment]')
    if (!first) throw new Error('Expected the first animated segment')
    act(() => {
      first.dispatchEvent(new Event('webkitAnimationEnd', { bubbles: true }))
      first.dispatchEvent(new Event('animationend', { bubbles: true }))
    })
    expect(first).not.toHaveClass('vestry-markdown-fade-in')
    view.rerender(<StreamingAgentMessage markdown="Existing words and more new words" />)
    act(() => vi.advanceTimersByTime(16))
    expect(view.container.querySelector('[data-markdown-segment]')).toBe(first)
    expect(first).not.toHaveClass('vestry-markdown-fade-in')
    expect(view.container.querySelectorAll('.vestry-markdown-fade-in').length).toBeGreaterThan(0)
    view.rerender(
      <StreamingAgentMessage markdown="Existing words and more new words" isStreaming={false} />
    )
    expect(view.container.querySelectorAll('.vestry-markdown-fade-in')).toHaveLength(0)
    expect(view.container).toHaveTextContent('Existing words and more new words')
  })

  it('preserves the existing Intl segment boundaries for CJK and combining characters', () => {
    const text = '中文说明 e\u0301 👨 unchanged'
    const expected = Array.from(
      new Intl.Segmenter(undefined, { granularity: 'word' }).segment(text),
      ({ segment }) => segment
    )
    const view = render(<StreamingAgentMessage markdown={text} />)
    expect(
      Array.from(
        view.container.querySelectorAll('[data-markdown-segment]'),
        (node) => node.textContent
      )
    ).toEqual(expected)
  })
})
