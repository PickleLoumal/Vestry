import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { Markdown } from './Markdown'

describe('Markdown', () => {
  it('links Dream profile revision IDs to the Dream profile', () => {
    const revisionId = '33ac380f-30a3-4c45-bde4-39f205429a9a'

    render(<Markdown content={`Profile revision: updated (Revision ID: ${revisionId})`} />)

    expect(screen.getByRole('link', { name: revisionId })).toHaveAttribute(
      'href',
      '/settings/memory/dream'
    )
  })

  it('does not send unrelated revision IDs to the Dream profile', () => {
    render(
      <Markdown content="Proposal revision (Revision ID: 33ac380f-30a3-4c45-bde4-39f205429a9a)" />
    )

    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })

  it('renders lists with compact hanging indents and controlled loose-list spacing', () => {
    const { container } = render(
      <Markdown
        content={[
          '1. 心理框架与焦虑常态化',
          '',
          '   第一段说明。',
          '',
          '   第二段说明。',
          '',
          '- 净资产：HKD 326,008',
          '- 流动资产：HKD 385,353',
        ].join('\n')}
      />
    )

    const orderedList = container.querySelector('ol')
    expect(orderedList).toHaveClass('list-decimal')
    expect(orderedList).toHaveClass('pl-5')
    expect(orderedList).toHaveClass('space-y-2.5')

    const unorderedList = container.querySelector('ul')
    expect(unorderedList).toHaveClass('list-disc')
    expect(unorderedList).toHaveClass('pl-5')
    expect(unorderedList).toHaveClass('space-y-2.5')

    const orderedItem = orderedList?.querySelector('li')
    expect(orderedItem).toHaveClass('pl-1')
    expect(orderedItem?.className).toContain('marker:text-brown-500/70')
    expect(orderedItem?.className).toContain('[&>p]:mb-2')
    expect(orderedItem?.className).toContain('[&>p:last-child]:mb-0')
  })

  it('renders markdown tables at full width with fixed columns and wrapping cells', () => {
    const { container } = render(
      <Markdown
        content={[
          '| 月份 | 餐饮 / HKD | 超市 / HKD | 咖啡 / HKD | 三项合计 / HKD |',
          '| - | - | - | - | - |',
          '| 2026-01 | 4,989.90 HKD | 3,278.39 HKD | 610.51 HKD | 8,878.80 HKD |',
        ].join('\n')}
      />
    )

    const tableWrapper = container.querySelector('table')?.parentElement
    expect(tableWrapper).toHaveClass('w-full')
    expect(tableWrapper).toHaveClass('max-w-full')
    expect(tableWrapper).toHaveClass('overflow-x-auto')

    const table = container.querySelector('table')
    expect(table).toHaveClass('w-full')
    expect(table).toHaveClass('min-w-[42rem]')
    expect(table).toHaveClass('table-fixed')

    const firstCell = container.querySelector('td')
    expect(firstCell?.className).not.toContain('w-px')
    expect(firstCell).toHaveClass('whitespace-normal')
    expect(firstCell).toHaveClass('break-words')
  })
})
