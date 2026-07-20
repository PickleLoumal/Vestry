import { act, fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { StructuredDocumentRenderer } from './StructuredDocumentRenderer'

const buildFact = (
  overrides: Partial<{
    id: string
    label: string
    display_value: string
    source: 'quant' | 'calc' | 'scout'
    kind: 'metric' | 'price' | 'ratio' | 'cashflow' | 'simulation' | 'derived'
    query_timestamp: string
    fact_scope: 'user_financial' | 'external_market' | 'derived'
  }> = {}
) => ({
  id: 'fact_0001',
  source: 'quant' as const,
  kind: 'metric' as const,
  label: 'Runway',
  display_value: 'USD 100',
  query_timestamp: '2026-03-23T00:00:00Z',
  fact_scope: 'user_financial' as const,
  ...overrides,
})

describe('StructuredDocumentRenderer', () => {
  it('renders prose currency amounts as readable text instead of one math expression', () => {
    const { container } = render(
      <StructuredDocumentRenderer
        parts={[
          {
            type: 'text',
            text: 'Based on monthly income of $6,000 and monthly expenses of $4,000. Outstanding balance of **$500 USD**, or a surplus of $500 USD?',
          },
        ]}
      />
    )

    expect(container).toHaveTextContent(
      'Based on monthly income of USD 6,000 and monthly expenses of USD 4,000.'
    )
    expect(container).toHaveTextContent('Outstanding balance of USD 500, or a surplus of USD 500?')
    expect(container.querySelector('.katex')).toBeNull()
  })

  it('renders proposal references at their exact position between narrative parts', () => {
    const renderProposalRef = vi.fn((groupId: string) => (
      <section data-testid={`proposal-ref-${groupId}`}>Proposal {groupId}</section>
    ))

    const { container } = render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: '请在下方查看提案。' },
          { type: 'proposal_ref', group_id: 'group-1' },
          { type: 'text', text: '审批后我会继续处理。' },
        ]}
        renderProposalRef={renderProposalRef}
      />
    )

    const intro = screen.getByText('请在下方查看提案。')
    const proposal = screen.getByTestId('proposal-ref-group-1')
    const followUp = screen.getByText('审批后我会继续处理。')

    expect(renderProposalRef).toHaveBeenCalledTimes(1)
    expect(renderProposalRef).toHaveBeenCalledWith('group-1')
    expect(intro.compareDocumentPosition(proposal) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(
      proposal.compareDocumentPosition(followUp) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
    expect(container.querySelectorAll('[data-proposal-ref="group-1"]')).toHaveLength(1)
  })

  it('links Dream profile revision IDs to the Dream profile', () => {
    const revisionId = '33ac380f-30a3-4c45-bde4-39f205429a9a'

    render(
      <StructuredDocumentRenderer
        parts={[
          {
            type: 'text',
            text: `Profile revision: updated (Revision ID: ${revisionId})`,
          },
        ]}
      />
    )

    expect(screen.getByRole('link', { name: revisionId })).toHaveAttribute(
      'href',
      '/settings/memory/dream'
    )
  })

  it('renders one assembled markdown document with headings, lists, bold text, and fact spans', () => {
    const handleSelect = vi.fn()

    render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: '## Summary\n\n- Runway is **' },
          { type: 'ref', fact_id: 'fact_0001' },
          { type: 'text', text: '** after this purchase.' },
        ]}
        facts={[buildFact()]}
        onFactSelect={handleSelect}
      />
    )

    expect(screen.getByRole('heading', { name: 'Summary' })).toBeInTheDocument()
    expect(screen.getByText(/Runway is/, { selector: 'li' })).toBeInTheDocument()

    const factButton = screen.getByRole('button', { name: 'USD 100' })
    expect(factButton).toBeInTheDocument()

    fireEvent.click(factButton)

    expect(handleSelect).toHaveBeenCalledWith('fact_0001')
    expect(screen.getByText(/after this purchase\./)).toBeInTheDocument()
  })

  it('passes factHoverScale to generated fact hovercards', () => {
    vi.useFakeTimers()

    try {
      render(
        <StructuredDocumentRenderer
          parts={[
            { type: 'text', text: 'Runway is ' },
            { type: 'ref', fact_id: 'fact_0001' },
            { type: 'text', text: '.' },
          ]}
          facts={[buildFact()]}
          factHoverScale={0.9}
        />
      )

      fireEvent.mouseEnter(screen.getByRole('button', { name: 'USD 100' }))
      act(() => vi.advanceTimersByTime(250))

      expect(screen.getByRole('tooltip')).toHaveStyle({
        transform: 'scale(0.9)',
        transformOrigin: 'top left',
      })
    } finally {
      vi.useRealTimers()
    }
  })

  it('replaces fact placeholders inside table cells and preserves surrounding text', () => {
    render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: '| Metric | Value |\n| - | - |\n| Cash runway | ' },
          { type: 'ref', fact_id: 'fact_0001' },
          { type: 'text', text: ' |\n| Debt ratio | ' },
          { type: 'ref', fact_id: 'fact_0002' },
          { type: 'text', text: ' |' },
        ]}
        facts={[
          buildFact(),
          buildFact({
            id: 'fact_0002',
            label: 'Debt ratio',
            display_value: '14%',
            source: 'calc',
            kind: 'ratio',
          }),
        ]}
      />
    )

    expect(screen.getByText('Cash runway')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'USD 100' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '14%' })).toBeInTheDocument()
  })

  it('renders markdown tables at full width with fixed columns and wrapping cells', () => {
    const { container } = render(
      <StructuredDocumentRenderer
        parts={[
          {
            type: 'text',
            text: [
              '| 支出分类 | 本周发生额 | 占本周总支出比例 | 预算执行状态与 CFO 穿透诊断 |',
              '| - | - | - | - |',
              '| 住房 | 5,200.00 HKD | 47.4% | 正常：月初刚性房租划扣，属于完全预期的固定支出。 |',
            ].join('\n'),
          },
        ]}
      />
    )

    const table = container.querySelector('table')
    expect(table).toHaveClass('w-full')
    expect(table).toHaveClass('min-w-[42rem]')
    expect(table).toHaveClass('table-fixed')

    const cells = container.querySelectorAll('td')
    expect(cells[0]?.className).not.toContain('w-px')
    expect(cells[0]?.className).toContain('whitespace-normal')
    expect(cells[0]?.className).toContain('break-words')
    expect(cells[3]?.className).toContain('whitespace-normal')
    expect(cells[3]?.className).toContain('break-words')
  })

  it('renders markdown lists with compact hanging indents and controlled loose-list spacing', () => {
    const { container } = render(
      <StructuredDocumentRenderer
        parts={[
          {
            type: 'text',
            text: [
              '1. 心理框架与焦虑常态化',
              '',
              '   第一段说明。',
              '',
              '- 净资产：',
              '',
              '  {{FACT:fact_0001}}',
            ].join('\n'),
          },
        ]}
        facts={[buildFact({ display_value: 'HKD 326,008' })]}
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
    expect(orderedItem?.className).toContain('marker:text-zinc-400')
    expect(orderedItem?.className).toContain('[&>p]:mb-2')
    expect(orderedItem?.className).toContain('[&>p:last-child]:mb-0')
    expect(screen.getByRole('button', { name: 'HKD 326,008' })).toBeInTheDocument()
  })

  it('hides citation brackets wrapping a resolved FACT token (`[ … ]`), keeping inner FactSpan only', () => {
    const { container } = render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: 'Momentum is broadly negative at [' },
          { type: 'ref', fact_id: 'fact_0001' },
          { type: 'text', text: '] week over week.' },
        ]}
        facts={[buildFact({ display_value: '-9.3%' })]}
      />
    )

    const p = container.querySelector('p')
    expect(p).toBeTruthy()
    expect(p?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
      'Momentum is broadly negative at -9.3% week over week.'
    )
    expect(screen.getByRole('button', { name: '-9.3%' })).toBeInTheDocument()
  })

  it('does not strip `[` when it is not the opening bracket glued before the FACT token', () => {
    render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: 'Exposure [not closed ' },
          { type: 'ref', fact_id: 'fact_0001' },
          { type: 'text', text: 'yet.' },
        ]}
        facts={[buildFact({ display_value: '-9.3%' })]}
      />
    )

    expect(screen.getByText(/\[/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '-9.3%' })).toBeInTheDocument()
  })

  it('strips opening `[` when punctuation follows FACT (no trailing `]` after placeholder)', () => {
    const { container } = render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: '负 [' },
          { type: 'ref', fact_id: 'fact_0001' },
          { type: 'text', text: ' , list continues.' },
        ]}
        facts={[buildFact({ display_value: '-9.3%' })]}
      />
    )

    const p = container.querySelector('p')
    expect(p?.textContent?.replace(/\s+/g, ' ').trim()).toBe('负 -9.3% , list continues.')
    expect(screen.getByRole('button', { name: '-9.3%' })).toBeInTheDocument()
  })

  it('shows a plain fallback marker when a fact placeholder has no matching fact row', () => {
    render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: 'Missing evidence ' },
          { type: 'ref', fact_id: 'fact_missing' },
          { type: 'text', text: ' should stay visible.' },
        ]}
        facts={[buildFact()]}
      />
    )

    expect(screen.getByText('[fact_missing]')).toBeInTheDocument()
    expect(screen.getByText(/should stay visible\./)).toBeInTheDocument()
  })

  it('renders fact tokens inside inline code as facts instead of gray code', () => {
    const { container } = render(
      <StructuredDocumentRenderer
        parts={[
          {
            type: 'text',
            text: '当前流动资产：`HKD {{FACT:q_007}}`；钻石防线（基于历史平均开销 `{{ fact : q_007 }}`）',
          },
        ]}
        facts={[buildFact({ id: 'q_007', display_value: '87,502' })]}
      />
    )

    expect(screen.getAllByRole('button', { name: '87,502' })).toHaveLength(2)
    expect(container.querySelector('code')).not.toBeInTheDocument()
    expect(container.querySelector('p')).not.toHaveTextContent('{{FACT:q_007}}')
  })

  it('keeps Chinese emphasized phrases in a strong node', () => {
    const { container } = render(
      <StructuredDocumentRenderer
        parts={[
          {
            type: 'text',
            text: '这属于**“受控的长期价值投入”**，不是短期开销。',
          },
        ]}
      />
    )

    const strong = container.querySelector('strong')
    expect(container.querySelector('p')).toHaveTextContent(
      '这属于“受控的长期价值投入”，不是短期开销。'
    )
    expect(strong).toHaveTextContent('受控的长期价值投入')
    expect(strong).toHaveClass('font-semibold')
  })

  it('repairs quoted bold text when a parenthetical follows the closing quote', () => {
    const { container } = render(
      <StructuredDocumentRenderer
        parts={[
          {
            type: 'text',
            text: '这种**“防御性安全垫”（阈值 2：六个月日常生活开销的无风险备用金）**应该加粗。',
          },
        ]}
      />
    )

    const paragraph = container.querySelector('p')
    const strong = container.querySelector('strong')

    expect(paragraph).toHaveTextContent(
      '这种“防御性安全垫”（阈值 2：六个月日常生活开销的无风险备用金）应该加粗。'
    )
    expect(paragraph).not.toHaveTextContent('**')
    expect(strong).toHaveTextContent('防御性安全垫”（阈值 2：六个月日常生活开销的无风险备用金')
    expect(strong).toHaveClass('font-semibold')
  })

  it('repairs raw strong markers around cited values and their suffix text', () => {
    render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: '寿命将变为**' },
          { type: 'ref', fact_id: 'fact_0001' },
          { type: 'text', text: '个月**（压力很低）。' },
        ]}
        facts={[buildFact({ display_value: '9999.0' })]}
      />
    )

    const citedValue = screen.getByRole('button', { name: '9999.0' })
    expect(screen.getByText(/寿命将变为/)).not.toHaveTextContent('**')
    expect(citedValue.closest('strong')).toHaveTextContent('9999.0个月')
    expect(citedValue.closest('strong')).toHaveClass('font-semibold')
    expect(citedValue).toHaveClass('font-semibold')
  })

  it('renders table artifacts inline between markdown text blocks without compressing travel columns', () => {
    const { container } = render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: 'Intro paragraph.' },
          { type: 'artifact_ref', artifact_id: 'travel_table' },
          { type: 'text', text: 'Follow-up analysis.' },
        ]}
        artifacts={[
          {
            artifact_id: 'travel_table',
            kind: 'table',
            title: 'Travel budget affordability',
            mime_type: 'application/vnd.vestry.table+json',
            provenance_ids: [],
            metadata: { inline: true },
            data: {
              table_kind: 'travel_budget_affordability',
              columns: [
                { key: 'label', label: '方案', source: 'input' },
                { key: 'trip_total', label: '总预算', value_type: 'currency', source: 'input' },
                { key: 'remaining_to_pay', label: '剩余待付', source: 'backend' },
                {
                  key: 'post_trip_liquid_assets',
                  label: '旅行后流动资产',
                  value_type: 'currency',
                  source: 'backend',
                },
                {
                  key: 'spend_to_liquid_assets_ratio',
                  label: '占流动资产比例',
                  value_type: 'percent',
                  source: 'backend',
                },
                {
                  key: 'recovery_months',
                  label: '恢复周期',
                  value_type: 'months',
                  source: 'backend',
                },
                {
                  key: 'is_within_threshold',
                  label: '达标',
                  value_type: 'boolean',
                  source: 'backend',
                },
                { key: 'verdict', label: '判断', source: 'llm_text' },
              ],
              rows: [
                {
                  scenario_id: 'user_budget',
                  label: '用户预算',
                  trip_total: 25000,
                  trip_total_display: 'HKD 25,000.00',
                  remaining_to_pay: 10000,
                  remaining_to_pay_display: 'HKD 10,000.00',
                  post_trip_liquid_assets: 62500,
                  post_trip_liquid_assets_display: 'HKD 62,500.00',
                  spend_to_liquid_assets_ratio: 0.235,
                  spend_to_liquid_assets_ratio_display: '23.5%',
                  recovery_months: 9,
                  recovery_months_display: '9 mo',
                  is_within_threshold: true,
                  verdict: '中度消耗，应急覆盖降至 2.5 个月，能覆盖东京基本吃住。',
                },
              ],
            },
          },
        ]}
      />
    )

    expect(screen.getByText('Intro paragraph.')).toBeInTheDocument()
    expect(screen.getByText('Travel budget affordability')).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: '剩余待付' })).toBeInTheDocument()
    expect(screen.getByText('HKD 10,000.00')).toBeInTheDocument()
    expect(screen.getByText('Follow-up analysis.')).toBeInTheDocument()

    const table = container.querySelector('table')
    expect(table).toHaveClass('table-auto')
    expect(table).toHaveClass('min-w-[88rem]')
    expect(table).not.toHaveClass('table-fixed')

    const firstCell = container.querySelector('td')
    expect(firstCell?.className).not.toContain('w-px')
    expect(firstCell?.className).toContain('min-w-[9rem]')
  })
})
