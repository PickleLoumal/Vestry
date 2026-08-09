import { answerPresentation } from '@/components/widgets/answerPresentation'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { splitStreamingMarkdown, StreamingAgentMessage } from '../StreamingAgentMessage'

describe('StreamingAgentMessage', () => {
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
    expect(screen.getByRole('table').parentElement).toHaveClass(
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
})
