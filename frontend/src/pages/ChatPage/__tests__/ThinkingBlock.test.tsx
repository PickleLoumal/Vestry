import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import userEvent from '@testing-library/user-event'
import { type ReactNode, createElement } from 'react'
import { describe, expect, it, vi } from 'vitest'

let shimmerMountCount = 0
const previewSource = vi.hoisted(() => vi.fn())
vi.mock('../ChatCsvPreview', async (importOriginal) => ({
  ...await importOriginal<typeof import('../ChatCsvPreview')>(),
  useChatSourcePreview: () => previewSource,
}))

vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'actor' } }) }))
vi.mock('@/hooks/useMemoryFiles', () => ({
  useMemoryWiki: () => ({ data: { pages: [{ id: 'goals/trip', title: '旅行计划' }] } }),
}))
vi.mock('@/hooks/useSessionTitles', () => ({
  useSessionTitles: () => ({ data: { titles: { 'source-session': '分期计划与自动扣款' } } }),
}))

vi.mock('framer-motion', async (importOriginal) => {
  const actual = await importOriginal<typeof import('framer-motion')>()
  const cache = new Map<string, ({ children, ...props }: { children?: ReactNode }) => JSX.Element>()
  const motion = new Proxy(
    {},
    {
      get: (_target, prop) => {
        const key = String(prop)
        if (!cache.has(key)) {
          cache.set(key, ({ children, ...props }: { children?: ReactNode }) =>
            createElement(key, props, children)
          )
        }
        return cache.get(key)
      },
    }
  )

  return {
    ...actual,
    motion,
    AnimatePresence: ({ children }: { children?: ReactNode }) => <>{children}</>,
    useReducedMotion: () => true,
  }
})

vi.mock('@/components/ai-elements/shimmer', async () => {
  const React = await import('react')
  return {
    Shimmer: ({ children, className, active = true }: { children: string; className?: string; active?: boolean }) => {
      React.useEffect(() => {
        shimmerMountCount += 1
      }, [])
      return (
        <span className={className} data-status-current="" data-testid={active ? 'thinking-shimmer' : undefined}>
          {children}
        </span>
      )
    },
  }
})

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ reportingCurrency: 'HKD' }),
}))

import { ChatScrollLayoutProvider } from '../ChatScrollLayoutContext'
import { ThinkingBlock, ToolActivityRow } from '../ThinkingBlock'
import type { RunTimelineItem } from '../types'

describe('ThinkingBlock', () => {
  it('mounts cold work details on first open and keeps the selected result when reopened', async () => {
    const user = userEvent.setup()
    const query: Extract<RunTimelineItem, { kind: 'tool' }> = {
      kind: 'tool', callId: 'past-accounts', toolName: 'vql_query',
      step: { type: 'log', agent: 'orchestrator', action: 'Completed vql_query' },
      details: {
        status: 'success',
        arguments: { domain: 'account', columns: ['name'] },
        output: { items: { accounts: { columns: { name: {} }, rows: [{ name: 'Travel savings' }] } } },
      },
    }
    const renderItem = vi.fn(() => (
      <ToolActivityRow step={query.step} toolName={query.toolName} details={query.details} />
    ))
    render(<ThinkingBlock steps={[]} runTimeline={[query]} startTime={0} isComplete
      completedDurationMs={2_000} renderRunItem={renderItem} />)
    const work = screen.getByRole('button', { name: 'Worked for 2s' })
    const panel = document.getElementById(work.getAttribute('aria-controls')!)
    expect(panel).toBeInTheDocument()
    expect(renderItem).not.toHaveBeenCalled()
    expect(panel).toBeEmptyDOMElement()
    await user.click(work)
    await user.click(screen.getByRole('button', {name:'Ledger'}))
    const result = screen.getByRole('button', { name: 'Queried Accounts' })
    await user.click(result)
    expect(screen.getByText('Travel savings')).toBeVisible()
    await user.click(work)
    expect(work).toHaveFocus()
    expect(panel).toHaveAttribute('aria-hidden', 'true')
    await user.keyboard('{Enter}')
    expect(screen.getByRole('button', { name: 'Queried Accounts' })).toBe(result)
    expect(result).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Travel savings')).toBeVisible()
    expect(renderItem).toHaveBeenCalledTimes(1)
  })

  it('shows a read memory topic title once', () => {
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed memories_read',
          metadata: { tool: 'memories_read', status: 'success' },
        }}
        details={{
          status: 'success',
          output: {
            path: 'knowledge/goals/aurora-trip.md',
            content: '---\n{"title":"挪威极光之旅"}\n---\n# 挪威极光之旅\n\n计划旅行。',
          },
        }}
      />
    )
    expect(screen.getAllByText('挪威极光之旅')).toHaveLength(1)
    expect(screen.queryByText('计划旅行。')).not.toBeInTheDocument()
    const preview = screen.getByRole('button', { name: 'Preview 挪威极光之旅' })
    expect(preview).not.toHaveAttribute('aria-expanded')
    fireEvent.click(preview)
    expect(previewSource).toHaveBeenLastCalledWith(expect.objectContaining({
      kind: 'memory', referenceId: 'goals/aurora-trip', body: expect.stringContaining('计划旅行。'),
    }))
  })

  it('shows memory search as a compact action with named source links', () => {
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed memories_search',
          metadata: { tool: 'memories_search', status: 'success' },
        }}
        details={{
          status: 'success',
          output: {
            queries: ['储蓄率', '旅行'],
            truncated: true,
            match_mode: { type: 'any' },
            matches: [
              { path: 'knowledge/goals/trip.md', match_line_number: 7, content: '安排出行。' },
            ],
          },
        }}
      />
    )
    fireEvent.click(screen.getByRole('button', { name: 'Searched memory topics' }))
    expect(screen.getByRole('button', { name: 'Preview 旅行计划' })).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    expect(screen.queryByText(/Any term|knowledge\/|Match line|安排出行/)).not.toBeInTheDocument()
    expect(screen.queryByText('More sources are available.')).not.toBeInTheDocument()
  })

  it('names the searched conversation without requiring expansion', () => {
    render(<ToolActivityRow step={{ type: 'log', agent: 'orchestrator', action: 'Completed memories_search', metadata: { tool: 'memories_search' } }}
      details={{ status: 'success', output: { path: 'sessions/source-session.jsonl', title: '分期计划与自动扣款', queries: ['提前还款'], matches: [] } }} />)
    expect(screen.getByRole('button', { name: 'Searched 分期计划与自动扣款' })).toBeInTheDocument()
  })

  it('shows the canonical failure reason when a memory call is rejected before execution', () => {
    const summary = 'Tool arguments are not valid JSON at line 1, column 10: Expecting value.'
    render(<ToolActivityRow step={{ type: 'log', agent: 'orchestrator', action: 'Failed memories_search', metadata: { tool: 'memories_search' } }}
      details={{ status: 'error', summary, output: { kind: 'tool_error', error: true, summary, error_code: 'tool_input_contract_invalid' } }} />)
    expect(screen.getByRole('alert')).toHaveTextContent(summary)
    expect(screen.queryByText('Could not complete this memory action.')).not.toBeInTheDocument()
  })

  it('does not present a queued organization job as a completed update', () => {
    render(<ToolActivityRow step={{ type: 'log', agent: 'orchestrator', action: 'Completed memories_organize', metadata: { tool: 'memories_organize' } }}
      details={{ status: 'success', output: { id: 'job-id', stage: 'queued' } }} />)
    expect(screen.getByText('Memory update queued')).toBeInTheDocument()
    expect(screen.queryByText('Updated')).not.toBeInTheDocument()
    expect(screen.queryByText('Organized memories')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Preview / })).not.toBeInTheDocument()
  })

  it('shows organization in progress until the awaited publication completes', () => {
    const step = { type: 'log' as const, agent: 'orchestrator', action: 'Calling memories_organize', metadata: { tool: 'memories_organize' } }
    const { rerender } = render(<ToolActivityRow step={step} isActive />)
    expect(screen.getByText('Organizing memories')).toBeInTheDocument()
    expect(screen.queryByText('Scheduling memory update')).not.toBeInTheDocument()
    expect(screen.queryByText('Organized memories')).not.toBeInTheDocument()

    rerender(<ToolActivityRow step={step} details={{ status: 'success', output: { id: 'job-id', stage: 'completed', updated_topics: ['goals/trip'] } }} />)
    expect(screen.getByText('Organized memories')).toBeInTheDocument()
    expect(screen.queryByText('Organizing memories')).not.toBeInTheDocument()
  })

  it('shows a failed organization result even when the tool returned normally', () => {
    const detail = 'Memory update stopped because the connection failed'
    render(<ToolActivityRow step={{ type: 'log', agent: 'orchestrator', action: 'Completed memories_organize', metadata: { tool: 'memories_organize' } }}
      details={{ status: 'success', output: { id: 'job-id', stage: 'failed', detail } }} />)
    expect(screen.getByText('Memory update failed')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(detail)
    expect(screen.queryByText('Memory update queued')).not.toBeInTheDocument()
    expect(screen.queryByText('Organized memories')).not.toBeInTheDocument()
  })

  it('describes a multi-conversation user-message query without exposing JSON syntax', () => {
    render(<ToolActivityRow step={{ type: 'log', agent: 'orchestrator', action: 'Completed memories_search', metadata: { tool: 'memories_search' } }}
      details={{ status: 'success', output: { path: ['sessions/first.jsonl', 'sessions/second.jsonl'], role: 'user', queries: [], matches: [
        { path: 'sessions/first.jsonl', title: '预算偏好' }, { path: 'sessions/second.jsonl', title: '旅行计划' },
      ] } }} />)
    fireEvent.click(screen.getByRole('button', { name: 'Searched your messages in past conversations' }))
    expect(screen.getByRole('button', { name: 'Preview 预算偏好' })).toBeInTheDocument()
    expect(screen.queryByText(/jsonl|session_meta|"role"/)).not.toBeInTheDocument()
  })

  it('resolves a JSONL memory read to its session title and omits transport metadata', () => {
    render(<ToolActivityRow step={{ type: 'log', agent: 'orchestrator', action: 'Completed memories_read', metadata: { tool: 'memories_read' } }}
      details={{ status: 'success', output: {
        path: 'sessions/source-session.jsonl', start_line_number: 1, truncated: true,
        content: JSON.stringify({ type: 'session_meta', payload: { cwd: '/private/runtime', session_id: 'source-session' } }),
      } }} />)
    const source = screen.getByRole('button', { name: 'Preview 分期计划与自动扣款' })
    expect(source).not.toHaveAttribute('title')
    expect(screen.queryByText(/jsonl|cwd|source-session/)).not.toBeInTheDocument()
    fireEvent.click(source)
    expect(previewSource).toHaveBeenLastCalledWith(expect.objectContaining({ kind: 'conversation', referenceId: 'source-session' }))
    expect(previewSource.mock.lastCall?.[0].body).toBeUndefined()
  })

  it('lists memory sources without file/type columns and opens the named conversation', () => {
    render(<ToolActivityRow step={{ type: 'log', agent: 'orchestrator', action: 'Completed memories_list', metadata: { tool: 'memories_list' } }}
      details={{ status: 'success', output: { path: 'sessions/', entries: [{ path: 'sessions/source-session.jsonl', entry_type: 'file' }] } }} />)
    fireEvent.click(screen.getByRole('button', { name: 'Browsed past conversations' }))
    fireEvent.click(screen.getByRole('button', { name: 'Preview 分期计划与自动扣款' }))
    expect(previewSource).toHaveBeenLastCalledWith(expect.objectContaining({ kind: 'conversation' }))
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    expect(screen.queryByText(/jsonl|File|Type/)).not.toBeInTheDocument()
  })

  it('describes a failed companion read using its filename and read verb', () => {
    render(<ToolActivityRow step={{ type: 'log', agent: 'orchestrator', action: 'Tool call failed',
      metadata: { tool: 'Skill' } }} details={{ status: 'error',
      arguments: { skill: 'bookkeeping', resource: 'payments.md' }, error: 'File unavailable' }} />)
    expect(screen.getByText('Failed to read')).toBeVisible()
    expect(screen.getByText('payments.md')).toBeVisible()
    expect(screen.getByText('File unavailable')).toBeVisible()
  })

  it('updates a memory topic with a single source action instead of a repeated summary', () => {
    render(<ToolActivityRow step={{ type: 'log', agent: 'orchestrator', action: 'Completed memories_save_page', metadata: { tool: 'memories_save_page' } }}
      details={{ status: 'success', summary: 'Updated installments.', output: { id: 'finance/installments', title: '分期计划', summary: 'Updated installments.', body: '记忆正文。' } }} />)
    expect(screen.getByText('Updated')).toBeInTheDocument()
    expect(screen.getAllByText('分期计划')).toHaveLength(1)
    expect(screen.queryByText('Updated installments.')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Preview 分期计划' })).not.toHaveAttribute('aria-expanded')
  })

  it('does not disclose a generic result summary already used as its action label', () => {
    const label = '用户的购机与消费分期、入账及信用卡还款口径。'
    render(<ToolActivityRow step={{ type: 'log', agent: 'orchestrator', action: label, metadata: { tool: 'topic_summary' } }}
      details={{ status: 'success', summary: label, output: { summary: label } }} />)
    expect(screen.getAllByText(label)).toHaveLength(1)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('expands a saved memory into its real diff and reopens the same revision', async () => {
    const patch = ['diff --git a/knowledge/finance/installments.md b/knowledge/finance/installments.md',
      '--- a/knowledge/finance/installments.md', '+++ b/knowledge/finance/installments.md',
      '@@ -1 +1 @@', '-Original preference.', '+Corrected preference.', ''].join('\n')
    const { container } = render(<MemoryRouter><ToolActivityRow
      step={{ type: 'log', agent: 'orchestrator', action: 'Completed memories_save_page', metadata: { tool: 'memories_save_page' } }}
      details={{ status: 'success', output: { id: 'finance/installments', title: '分期计划',
        changes: [{ id: 'finance/installments', title: '分期计划', kind: 'updated', diff: patch }] } }}
    /></MemoryRouter>)
    const toggle = screen.getByRole('button', { name: 'Updated 分期计划' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(toggle.querySelector('[data-vestry-icon="pencil"]')).not.toBeNull()
    expect(within(toggle).getByText('+1')).toBeInTheDocument()
    expect(within(toggle).getByText('−1')).toBeInTheDocument()
    expect(within(toggle).getByText('分期计划').classList).not.toContain('underline')
    expect(container.querySelector('diffs-container')).toBeNull()
    fireEvent.click(toggle)
    const diffText = () => container.querySelector('diffs-container')?.shadowRoot?.textContent
    await waitFor(() => expect(diffText()).toContain('Corrected preference.'))
    expect(diffText()).toContain('Original preference.')
    expect(screen.getByRole('button', { name: 'Copy changes for 分期计划' })).toBeInTheDocument()
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(toggle)
    await waitFor(() => expect(diffText()).toContain('Corrected preference.'))
  })

  it('expands a user-facing tool result without exposing invocation JSON', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed budget_history_read',
          metadata: { tool: 'budget_history_read', status: 'success' },
        }}
        details={{
          status: 'success',
          arguments: { months: 3 },
          summary: 'Loaded monthly spending',
          output: {
            budget_history: {
              currency: 'HKD',
              categories: [{ category: 'Dining', monthly_amounts: { '2026-11': '90071992547409.91' } }],
            },
          },
          durationMs: 18,
        }}
      />
    )

    const disclosure = screen.getByRole('button', {
      name: 'Completed work',
    })
    expect(disclosure).toHaveAttribute('aria-expanded', 'false')
    expect(disclosure).toHaveClass('vcw-tool-row-header')
    expect(document.getElementById(disclosure.getAttribute('aria-controls')!)).toBeNull()

    await user.click(disclosure)

    expect(disclosure).toHaveAttribute('aria-expanded', 'true')
    expect(document.getElementById(disclosure.getAttribute('aria-controls')!)).toBeVisible()
    expect(screen.queryByText('Loaded monthly spending')).not.toBeInTheDocument()
    expect(screen.getByText('Dining').closest('tr')).toHaveTextContent(/90,071,992,547,409\.91\s*HKD/)
    expect(screen.queryByText('Input')).not.toBeInTheDocument()
    expect(screen.queryByText('Output')).not.toBeInTheDocument()
    expect(screen.queryByText(/"monthly_amounts"/)).not.toBeInTheDocument()
  })

  it('tags tool-row layout changes for Working jump diagnostics', async () => {
    const user = userEvent.setup()
    const beginLayoutChange = vi.fn()
    const finishLayoutChange = vi.fn()
    render(
      <ChatScrollLayoutProvider coordinator={{ beginLayoutChange, finishLayoutChange }}>
        <ToolActivityRow
          step={{
            type: 'log',
            agent: 'orchestrator',
            action: 'Completed diagnostic_tool',
            metadata: { tool: 'diagnostic_tool', status: 'success' },
          }}
          details={{
            status: 'success',
            arguments: {},
            summary: 'Diagnostic result',
            output: { value: 1 },
          }}
        />
      </ChatScrollLayoutProvider>
    )

    await user.click(screen.getByRole('button', { name: 'Completed work' }))

    expect(beginLayoutChange).toHaveBeenCalledWith(
      expect.objectContaining({ source: 'tool-row', action: 'expand' })
    )
    expect(finishLayoutChange).toHaveBeenCalledTimes(1)
  })

  it('renders canonical analysis_exec results through the recovered Codex shell surface', async () => {
    const user = userEvent.setup()
    const command = 'node -e "console.log(\'idle cash: 42000\')"'
    const { container } = render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed analysis_exec',
          metadata: { tool: 'analysis_exec', status: 'success' },
        }}
        details={{
          status: 'success',
          arguments: { cmd: command },
          summary: 'Analysis command completed.',
          output: {
            status: 'succeeded',
            command,
            stdout: { text: '\u001b[32midle cash: 42000\u001b[0m\n' },
            stderr: { text: '' },
            exit_code: 0,
            summary: 'Analysis command completed.',
          },
        }}
      />
    )

    await user.click(screen.getByRole('button', { name: /Ran node/ }))

    expect(container.querySelector('[data-analysis-command-surface]')).toHaveClass('cw-terminal-block')
    expect(screen.getByLabelText(`$ ${command}`)).toBeVisible()
    expect(screen.getByText('idle cash: 42000')).toHaveClass('ansi-green-fg')
    expect(screen.getByText('Success')).toBeVisible()
    expect(container.querySelector('.cw-terminal-success-icon')).not.toBeNull()
    expect(screen.queryByText('Analysis command completed.')).not.toBeInTheDocument()
  })

  it('distinguishes failed result validation from a successful process exit', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed analysis_exec',
          metadata: { tool: 'analysis_exec', status: 'error' },
        }}
        details={{
          status: 'error',
          arguments: { cmd: 'python3 calc.py' },
          output: {
            status: 'failed',
            command: 'python3 calc.py',
            stdout: { text: '' },
            stderr: { text: '' },
            exit_code: 0,
            error_code: 'analysis_result_invalid',
            error_message: "derivation input 'aug_gift' is not bound or a result key",
          },
        }}
      />
    )
    await user.click(screen.getByRole('button', { name: /Failed python3/ }))
    expect(screen.getByText('Command completed; result validation failed')).toBeVisible()
    expect(
      screen.getByText("derivation input 'aug_gift' is not bound or a result key")
    ).toBeVisible()
    expect(screen.queryByText('No output')).not.toBeInTheDocument()
    expect(screen.queryByText('Exit code 0')).not.toBeInTheDocument()
  })

  it('shows rejected-value diagnostics while independent results remain published', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed analysis_exec',
          metadata: { tool: 'analysis_exec', status: 'success' },
        }}
        details={{
          status: 'success',
          arguments: { cmd: 'python3 calc.py' },
          output: {
            status: 'succeeded',
            command: 'python3 calc.py',
            exit_code: 0,
            values: [{ key: 'income', value: '100', currency: 'HKD' }],
            value_errors: ["value 'balance': incompatible currency and monthly rate"],
            stdout: { text: '' },
            stderr: { text: '' },
          },
        }}
      />
    )
    await user.click(screen.getByRole('button', { name: /Ran python3/ }))
    expect(screen.getByText('Valid results published; some values rejected')).toBeVisible()
    expect(
      screen.getByText("value 'balance': incompatible currency and monthly rate")
    ).toBeVisible()
    expect(screen.queryByText('Success')).not.toBeInTheDocument()
    expect(screen.queryByText('No output')).not.toBeInTheDocument()
  })

  it('renders grouped financial indicators through the standard table and MoneyParts', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed analysis_exec',
          metadata: { tool: 'analysis_exec', status: 'success' },
        }}
        details={{
          status: 'success',
          output: {
            indicator_values: [
              {
                indicator: 'Portfolio Value',
                value: 98450.75,
                currency: 'HKD',
                group: 'scenario',
              },
              {
                indicator: 'Maximum Drawdown',
                value: '-12.4%',
                group: 'scenario',
              },
            ],
          },
        }}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Completed work' }))

    const table = within(screen.getByRole('table', { name: 'Financial metrics' }))
    expect(table.getByRole('columnheader', { name: 'Group' })).toBeVisible()
    expect(table.getByText('Scenario')).toBeVisible()
    expect(table.getByLabelText('98,450.75 HKD')).toBeVisible()
  })

  it('renders the requested FX pair with explicit conversion direction', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed market_fx_rates',
          metadata: { tool: 'market_fx_rates', status: 'success' },
        }}
        details={{
          status: 'success',
          output: {
            base_currency: 'CNY',
            quote_currency: 'HKD',
            rate: 1.100123456789,
            rate_as_of: '2026-09-18',
            availability: 'available',
          },
        }}
      />
    )
    await user.click(screen.getByRole('button', { name: /Looked up FX rate · CNY → HKD/ }))
    expect(screen.getByText('CNY → HKD')).toBeVisible()
    expect(screen.getByText('1.100123 HKD/CNY')).toBeVisible()
  })

  it('renders ticker results through the standard quote table and MoneyParts', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed market_quote_history',
          metadata: { tool: 'market_quote_history', status: 'success' },
        }}
        details={{
          status: 'success',
          output: {
            ticker_values: [
              {
                ticker: 'AAPL',
                price: 231.42,
                currency: 'USD',
                change_percent: 1.25,
                source: 'https://finance.example.com/aapl',
              },
            ],
          },
        }}
      />
    )

    await user.click(screen.getByRole('button', { name: /Looked up price history · AAPL/ }))

    const table = within(screen.getByRole('table', { name: 'Market quotes' }))
    expect(table.getByRole('rowheader', { name: 'AAPL' })).toBeVisible()
    expect(table.getByLabelText('231.42 USD')).toBeVisible()
    expect(table.getByText('+1.25%')).toBeVisible()
    expect(table.getByText('finance.example.com')).toBeVisible()
  })

  it('renders ledger transaction query rows as a user-facing result table', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed ledger_transactions_query',
          metadata: { tool: 'ledger_transactions_query', status: 'success' },
        }}
        details={{
          status: 'success',
          summary: 'Ledger Transactions Query returned 1 matching row',
          output: {
            items: [
              {
                transaction_id: 'tx-1',
                transaction_date: '2026-08-15',
                description: 'MTR fare',
                category: '交通',
                account_name: 'HSBC',
                amount: '12.50',
                currency: 'HKD',
              },
            ],
          },
        }}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Completed work' }))

    const table = within(screen.getByRole('table', { name: 'Ledger transactions' }))
    expect(table.getByRole('rowheader', { name: 'MTR fare' })).toBeVisible()
    expect(table.getByText('2026-08-15')).toBeVisible()
    expect(table.getByText('交通')).toBeVisible()
    expect(table.getByText('HSBC')).toBeVisible()
    expect(table.getByLabelText('12.50 HKD')).toBeVisible()
    expect(screen.queryByText(/returned 1 matching row/)).not.toBeInTheDocument()
  })

  it('renders every canonical statement cycle instead of retired card forecast fields', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log', agent: 'orchestrator', action: 'Completed ledger_card_statement_read',
          metadata: { tool: 'ledger_card_statement_read', status: 'success' },
        }}
        details={{
          status: 'success',
          output: { cards: [{
            account_id: 'card-1', account_name: 'Pluse CNY', currency: 'CNY',
            statements: [
              { id: 'oct', cycle_start_date: '2026-09-06', closing_date: '2026-10-06',
                due_date: '2026-11-02', statement_balance: '1981.30', remaining_due: '1881.30' },
              { id: 'sep', cycle_start_date: '2026-08-06', closing_date: '2026-09-06',
                due_date: '2026-10-02', statement_balance: '120.00', remaining_due: '0.00' },
            ],
          }, { account_id: 'empty', account_name: 'No statements', currency: 'HKD', statements: [] }] },
        }}
      />
    )
    await user.click(screen.getByRole('button', { name: 'Completed work' }))
    const table = within(screen.getByRole('table', { name: 'Card statements' }))
    expect(table.getAllByRole('row')).toHaveLength(3)
    const october = table.getByText('2026-09-06 to 2026-10-06').closest('tr')
    expect(october).toHaveTextContent('2026-11-02')
    expect(october).toHaveTextContent(/1,981\.30\s*CNY/)
    expect(october).toHaveTextContent(/1,881\.30\s*CNY/)
    expect(table.getByText('2026-08-06 to 2026-09-06').closest('tr')).toHaveTextContent(/0\.00\s*CNY/)
    expect(table.queryByText('No statements')).not.toBeInTheDocument()
  })

  it('renders ledger account rows instead of the returned-row summary', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed ledger_accounts_read',
          metadata: { tool: 'ledger_accounts_read', status: 'success' },
        }}
        details={{
          status: 'success',
          summary: 'Ledger Accounts Read returned 2 rows',
          output: {
            accounts: [
              {
                id: 'account-1',
                name: 'HSBC Everyday',
                type: 'checking',
                currency_code: 'HKD',
                current_balance: 28450.25,

                include_net_worth: true,
                last_activity_date: '2026-08-15',
              },
              {
                id: 'account-2',
                name: 'Visa Signature',
                type: 'credit_card',
                currency_code: 'HKD',
                current_balance: -1520,

                include_net_worth: true,
                last_activity_date: '2026-08-14',
              },
            ],
            count: 2,
          },
        }}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Completed work' }))

    const table = within(screen.getByRole('table', { name: 'Ledger accounts' }))
    expect(table.getByRole('rowheader', { name: 'HSBC Everyday' }).closest('tr')).toHaveTextContent(
      /28,450\.25\s*HKD/
    )
    expect(table.getByText('Checking')).toBeVisible()
    expect(
      table.getByRole('rowheader', { name: 'Visa Signature' }).closest('tr')
    ).toHaveTextContent(/-1,520\s*HKD/)
    expect(screen.queryByText('Ledger Accounts Read returned 2 rows')).not.toBeInTheDocument()
  })

  it('renders tool search matches as a capability table instead of a count summary', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed tool_search',
          metadata: { tool: 'tool_search', status: 'success' },
        }}
        details={{
          status: 'success',
          summary: 'Found 1 callable capabilities.',
          output: {
            results: [
              {
                tool_ref: 'goal_portfolio_read@1',
                name: 'goal_portfolio_read',
                namespace: 'goal',
                permission_class: 'read',
                readiness: 'ready',
              },
            ],
          },
        }}
      />
    )

    expect(screen.queryByText('Tool Search')).not.toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('renders subscription search matches as subscription records instead of a tool summary', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed subscription_search',
          metadata: { tool: 'subscription_search', status: 'success' },
        }}
        details={{
          status: 'success',
          summary: 'Completed subscription_search',
          output: {
            count: 1,
            subscriptions: [
              {
                id: 'subscription-linear',
                name: 'Linear',
                source_url: 'https://linear.app/settings/plans',
                amount: 160,
                currency: 'HKD',
                schedule: { frequency: 'monthly' },
                next_due_date: '2026-09-20',
                active: true,
              },
            ],
          },
        }}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Completed work' }))

    const table = within(screen.getByRole('table', { name: 'Subscription search results' }))
    expect(
      within(table.getByRole('rowheader', { name: 'Linear' })).getByRole('link')
    ).toHaveAttribute('href', 'https://linear.app/settings/plans')
    expect(table.getByText('Monthly')).toBeVisible()
    expect(table.getByText('2026-09-20')).toBeVisible()
    expect(table.getByLabelText('160 HKD')).toBeVisible()
    expect(table.getByText('Active')).toBeVisible()
    expect(screen.queryByText('Completed subscription_search')).not.toBeInTheDocument()
  })

  it('renders Goal portfolio rows instead of the tool summary', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed goal_portfolio_read',
          metadata: { tool: 'goal_portfolio_read', status: 'success' },
        }}
        details={{
          status: 'success',
          summary: 'Reading Goal portfolio',
          output: {
            tool_name: 'goal_portfolio_read',
            reporting_currency: 'HKD',
            goals: [
              {
                id: 'goal-1',
                lifecycle_state: 'active',
                definition: { title: 'Norway aurora trip', priority: 'high' },
                assessment: { health: 'critical' },
                funding: { current_amount: '0.00' },
              },
            ],
          },
        }}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Completed work' }))

    const table = within(screen.getByRole('table', { name: 'Goal portfolio' }))
    expect(table.getByRole('rowheader', { name: 'Norway aurora trip' })).toBeVisible()
    expect(table.getByText('Active')).toBeVisible()
    expect(table.getByText('Critical')).toBeVisible()
    expect(table.getByText('High')).toBeVisible()
    expect(table.getByLabelText('0.00 HKD')).toBeVisible()
    expect(screen.queryByText('Reading Goal portfolio')).not.toBeInTheDocument()
  })

  it('expands a resolved question row into read-only question and stable-id answer details', async () => {
    const user = userEvent.setup()

    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Asked 1 question',
          metadata: {
            tool: 'ask_user_question',
            call_id: 'call-question-1',
            arguments: {
              questions: [
                {
                  question_id: 'question-account',
                  header: 'Account',
                  question: 'Which account?',
                  multiSelect: false,
                  options: [
                    { label: 'Checking', description: 'Daily spending' },
                    { label: 'Savings', description: 'Cash reserve' },
                  ],
                },
              ],
              answers: {
                'question-account': 'Savings',
                'Which account?': 'Checking',
              },
            },
          },
        }}
      />
    )

    const disclosure = screen.getByRole('button', { name: /Answered 1 question/ })
    expect(disclosure).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('Which account?')).not.toBeInTheDocument()

    await user.click(disclosure)

    expect(disclosure).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Which account?')).toBeVisible()
    expect(screen.getByText('Savings')).toBeVisible()
    expect(screen.queryByText('Checking')).not.toBeInTheDocument()
    expect(screen.getAllByRole('button')).toEqual([disclosure])
  })

  it('expands a legacy resolved question whose answer is keyed only by question text', async () => {
    const user = userEvent.setup()

    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Asked 1 question',
          metadata: {
            tool: 'ask_user_question',
            call_id: 'call-question-legacy',
            arguments: {
              questions: [
                {
                  header: 'Account',
                  question: 'Which legacy account?',
                  multiSelect: false,
                  options: [
                    { label: 'Checking', description: 'Daily spending' },
                    { label: 'Savings', description: 'Cash reserve' },
                  ],
                },
              ],
              answers: {
                'Which legacy account?': 'Checking',
              },
            },
          },
        }}
      />
    )

    const disclosure = screen.getByRole('button', { name: /Answered 1 question/ })
    expect(disclosure).toHaveAttribute('aria-expanded', 'false')

    await user.click(disclosure)

    expect(disclosure).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Which legacy account?')).toBeVisible()
    expect(screen.getByText('Checking')).toBeVisible()
  })

  it('renders completed clarification questions and answers without a duplicate summary', async () => {
    const user = userEvent.setup()

    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Executed ask_user_question',
          metadata: {
            tool: 'ask_user_question',
            status: 'success',
            display: {
              schema_version: 2,
              user_facing_name: 'Clarification',
              group: 'chat',
              capability_kind: 'action',
              interaction_kind: 'question',
              activity_surface: 'work',
              result_surface: 'interaction',
              collapse_kind: 'default',
              result_kind: 'table',
              transparent_wrapper: false,
              render_grouped: false,
              hidden: false,
              state: 'success',
            },
          },
        }}
        details={{
          status: 'success',
          summary: "Processing User's answer",
          output: {
            kind: 'ask_user_question_result',
            questions: [
              {
                question_id: 'question-account',
                header: 'Account',
                question: '晚餐用哪个账户支付？',
                multiSelect: false,
                options: [{ label: 'HSBC Mastercard', description: 'Recommended' }],
              },
              {
                question_id: 'question-budget',
                header: 'Budget tag',
                question: '宜家购物记入哪个预算标签？',
                multiSelect: false,
                options: [{ label: 'Unexpected Expenses', description: 'Recommended' }],
              },
            ],
            answer_records: [
              {
                question_id: 'question-account',
                question: '晚餐用哪个账户支付？',
                answer: 'HSBC Mastercard',
              },
              {
                question_id: 'question-budget',
                question: '宜家购物记入哪个预算标签？',
                answer: 'Unexpected Expenses',
              },
            ],
          },
        }}
      />
    )

    const disclosure = screen.getByRole('button', { name: 'Answered 2 questions' })
    await user.click(disclosure)

    expect(screen.getByText('晚餐用哪个账户支付？')).toBeVisible()
    expect(screen.getByText('HSBC Mastercard')).toBeVisible()
    expect(screen.getByText('宜家购物记入哪个预算标签？')).toBeVisible()
    expect(screen.getByText('Unexpected Expenses')).toBeVisible()
    expect(screen.queryByText("Processing User's answer")).not.toBeInTheDocument()
    expect(screen.queryByText('ask_user_question')).not.toBeInTheDocument()
  })

  it('collapses completed thinking by default and toggles the preview from the summary button', async () => {
    const user = userEvent.setup()
    const beginLayoutChange = vi.fn()
    const finishLayoutChange = vi.fn()

    render(
      <ChatScrollLayoutProvider coordinator={{ beginLayoutChange, finishLayoutChange }}>
        <ThinkingBlock
          steps={[
            {
              type: 'log',
              agent: 'orchestrator',
              action: 'Verification passed',
              timestamp: 1,
              elapsed_ms: 1000,
              metadata: {},
            },
          ]}
          startTime={0}
          isComplete
        />
      </ChatScrollLayoutProvider>
    )

    expect(screen.queryByRole('region', { name: 'Work timeline' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Worked for 1s/ }))

    expect(screen.getByRole('region', { name: 'Work timeline' })).toBeInTheDocument()
    expect(beginLayoutChange).toHaveBeenCalledTimes(1)
    expect(beginLayoutChange).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({ source: 'working', action: 'expand' })
    )
    expect(finishLayoutChange).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: /Worked for 1s/ }))

    expect(screen.queryByRole('region', { name: 'Work timeline' })).not.toBeInTheDocument()
    expect(beginLayoutChange).toHaveBeenCalledTimes(2)
    expect(beginLayoutChange).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({ source: 'working', action: 'collapse' })
    )
    expect(finishLayoutChange).toHaveBeenCalledTimes(2)
  })

  it('keeps the user bubble between its work slices with one disclosure and no repeated duration', async () => {
    const user = userEvent.setup()
    const items: RunTimelineItem[] = [
      {kind: 'commentary', phase: 'commentary', itemId: 'before', text: 'Checking June entries.', completedAtMs: 1},
      {kind: 'steering_user_message', itemId: 'steer-1', targetTurnId: 'turn-1', content: 'Use July instead.'},
      {kind: 'commentary', phase: 'commentary', itemId: 'after', text: 'Checking July entries.', completedAtMs: 2},
    ]
    const view = (isComplete: boolean, displayPhase?: 'answering') => (
      <ThinkingBlock steps={[]} runTimeline={items} startTime={0} isComplete={isComplete}
        displayPhase={displayPhase} completedDurationMs={1_000} />
    )
    const { container, rerender } = render(view(true))
    const bubble = screen.getByText('Use July instead.').closest('[data-user-message-bubble]')
    expect(bubble).toBeVisible()
    expect(container.querySelectorAll('[data-steering-user-message]')).toHaveLength(1)
    expect(container.querySelector('[data-run-activity-timeline]')).toBeNull()
    const heading = screen.getByRole('button', { name: 'Worked for 1s' })
    const panelIds = heading.getAttribute('aria-controls')!.split(' ')
    expect(panelIds).toHaveLength(2)
    for (const id of panelIds) expect(document.getElementById(id)).toHaveAttribute('inert')
    await user.click(heading)
    const [before, after] = container.querySelectorAll('[data-run-timeline-item="commentary"]')
    expect(before).toHaveTextContent('Checking June entries.')
    expect(after).toHaveTextContent('Checking July entries.')
    expect(before.compareDocumentPosition(bubble!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(bubble!.compareDocumentPosition(after)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    await user.click(heading)
    expect(bubble).toBeVisible()
    expect(screen.queryByRole('region', { name: /Work timeline/ })).not.toBeInTheDocument()
    rerender(view(false))
    expect(screen.getAllByText('Use July instead.')).toHaveLength(1)
    expect(screen.getByText('Use July instead.').closest('[data-user-message-bubble]')).toBe(bubble)
    expect(before).toBeVisible()
    expect(after).toBeVisible()
    rerender(view(false, 'answering'))
    expect(screen.getAllByText('Use July instead.')).toHaveLength(1)
    expect(bubble).toBeVisible()
    expect(screen.getAllByRole('button', { name: 'Worked for 1s' })).toHaveLength(1)
    expect(screen.queryByRole('region', { name: /Work timeline/ })).not.toBeInTheDocument()
  })

  it('keeps a pending action accessible between two steering messages while the answer streams', async () => {
    const accepted = vi.fn()
    const steer = (id: string, content: string): RunTimelineItem => ({
      kind: 'steering_user_message', itemId: id, targetTurnId: 'turn', content,
    })
    const items: RunTimelineItem[] = [
      steer('first', 'Include the transfer.'),
      { kind: 'permission', callId: 'save', permission: {
        callId: 'save', toolName: 'save_entry', arguments: {}, decision: 'ask', status: 'pending',
      } },
      steer('second', 'Use my travel account.'),
    ]
    const { container } = render(<ThinkingBlock steps={[]} runTimeline={items} startTime={0}
      isComplete={false} displayPhase="answering" keepActionsVisible collapseOnComplete={false}
      renderRunItem={item => item.kind === 'permission' && <button onClick={accepted}>Review entry</button>} />)
    const review = screen.getByRole('button', { name: 'Review entry' })
    const [first, second] = container.querySelectorAll('[data-steering-user-message]')
    expect(first).toHaveTextContent('Include the transfer.')
    expect(second).toHaveTextContent('Use my travel account.')
    expect(first.compareDocumentPosition(review)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(review.compareDocumentPosition(second)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    await userEvent.click(review)
    expect(accepted).toHaveBeenCalledOnce()
  })

  it('keeps live work inline while its individual results can be opened and closed', async () => {
    const user = userEvent.setup()
    const beginLayoutChange = vi.fn()
    const finishLayoutChange = vi.fn()

    render(
      <ChatScrollLayoutProvider coordinator={{ beginLayoutChange, finishLayoutChange }}>
        <ThinkingBlock
          steps={[
            {
              type: 'log',
              agent: 'orchestrator',
              action: 'Matched 1 skill',
              timestamp: 1,
              elapsed_ms: 1000,
              metadata: { source: 'skill', skills: ['cash-flow'] },
            },
          ]}
          startTime={Date.now()}
          isComplete={false}
        />
      </ChatScrollLayoutProvider>
    )

    const timeline = screen.getByRole('region', { name: 'Work timeline' })
    expect(screen.queryByRole('button', { name: /^Working/ })).not.toBeInTheDocument()
    const toggle = within(timeline).getByRole('button', { name: 'Matched 1 skill' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')

    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(within(timeline).getByText('cash-flow')).toBeVisible()

    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(timeline).toBeVisible()
    expect(beginLayoutChange).toHaveBeenCalledTimes(2)
    expect(beginLayoutChange).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({ source: 'tool-row', action: 'expand' })
    )
    expect(beginLayoutChange).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({ source: 'tool-row', action: 'collapse' })
    )
    expect(finishLayoutChange).toHaveBeenCalledTimes(2)
  })

  it('automatically collapses an expanded work block when it becomes complete', () => {
    const beginLayoutChange = vi.fn()
    const finishLayoutChange = vi.fn()
    const activity = {
      type: 'log' as const,
      agent: 'orchestrator',
      action: 'Checked the March transactions',
      timestamp: 1,
      elapsed_ms: 1000,
      metadata: {},
    }
    const { rerender } = render(
      <ChatScrollLayoutProvider coordinator={{ beginLayoutChange, finishLayoutChange }}>
        <ThinkingBlock steps={[activity]} startTime={0} isComplete={false} />
      </ChatScrollLayoutProvider>
    )

    expect(screen.getByRole('region', { name: 'Work timeline' })).toBeInTheDocument()

    rerender(
      <ChatScrollLayoutProvider coordinator={{ beginLayoutChange, finishLayoutChange }}>
        <ThinkingBlock steps={[activity]} startTime={0} isComplete />
      </ChatScrollLayoutProvider>
    )

    expect(screen.queryByRole('region', { name: 'Work timeline' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Worked for 1s/ })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
    expect(beginLayoutChange).toHaveBeenCalledTimes(1)
    expect(beginLayoutChange).toHaveBeenCalledWith(
      expect.objectContaining({ source: 'working', action: 'auto-collapse' })
    )
    expect(finishLayoutChange).toHaveBeenCalledTimes(1)
  })

  it('formats completed work duration as integer hours, minutes, and seconds', () => {
    render(<ThinkingBlock steps={[]} startTime={0} isComplete completedDurationMs={3_748_500} />)

    expect(screen.getByText('Worked for 1h 2m 29s')).toBeVisible()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.queryByText(/\d+\.\d+s/)).not.toBeInTheDocument()
  })

  it('has no work divider or empty disclosure for a zero-duration turn containing only housekeeping', () => {
    const { container } = render(
      <ThinkingBlock steps={[
        { type: 'log', agent: 'orchestrator', action: 'Completed tool_search', elapsed_ms: 0 },
        { type: 'log', agent: 'orchestrator', action: 'Analysis complete', elapsed_ms: 0 },
      ]} startTime={0} isComplete completedDurationMs={0} />
    )

    expect(container).toBeEmptyDOMElement()
  })

  it('uses an active preparation label until public content arrives, without retaining a second header', () => {
    const preparation = {
      kind: 'work_activity' as const, itemId: 'context', activityKey: 'reviewing_context' as const,
      status: 'started' as const, metadata: {},
    }
    const props = { steps: [], startTime: Date.now() - 4000, isComplete: false }
    const view = render(<ThinkingBlock {...props} runTimeline={[preparation]} />)
    expect(screen.getByText('Reviewing relevant context')).toBeVisible()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Work timeline' })).not.toBeInTheDocument()
    expect(screen.queryByText(/Working for/)).not.toBeInTheDocument()

    view.rerender(<ThinkingBlock {...props} runTimeline={[preparation, {
      kind: 'commentary', itemId: 'plan', phase: 'commentary',
      text: 'Checking your March charges.', completedAtMs: 5000,
    }]} />)
    expect(screen.getByRole('region', { name: 'Work timeline' })).toHaveTextContent('Checking your March charges.')
    expect(screen.queryByText('Reviewing relevant context')).not.toBeInTheDocument()
    expect(view.container.querySelector('[data-thinking-summary]')).toBeNull()
  })

  it('collapses ordered work activity with the existing thinking preview', async () => {
    const user = userEvent.setup()

    render(
      <ThinkingBlock
        steps={[]}
        runTimeline={[
          {
            kind: 'tool',
            callId: 'call-1',
            toolName: 'example_read',
            step: {
              type: 'log',
              agent: 'orchestrator',
              action: 'Completed example_read',
            },
          },
          {
            kind: 'activity',
            itemId: 'run-1:4:0',
            step: {
              type: 'log',
              agent: 'guardian',
              action: 'Verification passed',
            },
          },
        ]}
        messageScopeId="message-42"
        startTime={0}
        isComplete
        completedDurationMs={2500}
      />
    )

    expect(screen.queryByText('Completed work')).not.toBeInTheDocument()
    const work = screen.getByRole('button', { name: /Worked for 3s/ })
    const disclosure = document.getElementById(work.getAttribute('aria-controls')!)
    expect(disclosure).toHaveAttribute('aria-hidden', 'true')

    await user.click(work)

    const timelineRegion = screen.getByRole('region', { name: 'Work timeline' })
    const timeline = within(timelineRegion)
    const text = timelineRegion.textContent ?? ''
    expect(text.indexOf('Completed work')).toBeLessThan(text.indexOf('Verification passed'))
    const tool = timeline.getByText('Completed work')
    expect(tool).toBeInTheDocument()
    expect(timeline.getByText('Verification passed')).toBeInTheDocument()

    await user.click(work)

    expect(screen.queryByRole('region', { name: 'Work timeline' })).not.toBeInTheDocument()
    expect(screen.getByText('Completed work')).toBe(tool)
    expect(disclosure).toHaveAttribute('aria-hidden', 'true')
  })

  it('does not lock to 0s when reasoning_delta elapsed_ms is persisted as 0 (missing on wire)', async () => {
    const user = userEvent.setup()
    render(
      <ThinkingBlock
        steps={[
          { type: 'reasoning_delta', text: 'Thinking…', timestamp: 1, elapsed_ms: 0 },
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Verification passed',
            timestamp: 2,
            elapsed_ms: 2500,
            metadata: {},
          },
        ]}
        startTime={0}
        isComplete
      />
    )

    await user.click(screen.getByRole('button', { name: /Worked for 3s/ }))
  })

  it('shows a live timer in the empty Working status', () => {
    vi.useFakeTimers()
    try {
      vi.setSystemTime(new Date('2026-07-23T03:00:10.000Z'))
      const view = render(
        <ThinkingBlock
          steps={[]}
          startTime={new Date('2026-07-23T03:00:00.000Z').getTime()}
          isComplete={false}
        />
      )

      expect(screen.getByText('Working for 10s')).toBeInTheDocument()
      act(() => vi.advanceTimersByTime(2000))
      expect(screen.getByText('Working for 12s')).toBeInTheDocument()
      view.rerender(
        <ThinkingBlock
          steps={[]}
          startTime={new Date('2026-07-23T03:00:00.000Z').getTime()}
          isComplete
        />
      )
      expect(screen.getByText('Worked for 12s')).toBeVisible()
      expect(screen.queryByRole('button')).not.toBeInTheDocument()
      expect(screen.queryByText('Thinking')).not.toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps a completed block expanded when collapse-on-complete is disabled', () => {
    render(
      <ThinkingBlock
        steps={[]}
        runTimeline={[
          {
            kind: 'activity',
            itemId: 'pending-context',
            step: {
              type: 'log',
              agent: 'orchestrator',
              action: 'Waiting for input',
            },
          },
        ]}
        startTime={0}
        isComplete
        collapseOnComplete={false}
      />
    )

    expect(screen.getByRole('button', { name: 'Work details' })).toHaveAttribute(
      'aria-expanded',
      'true'
    )
    expect(screen.getByText('Waiting for input')).toBeInTheDocument()
  })

  it('ignores reasoning text and retained reasoning deltas while keeping tool rows', () => {
    render(
      <ThinkingBlock
        steps={[
          { type: 'reasoning_delta', text: 'last chunk', timestamp: 2, elapsed_ms: 2000 },
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Completed Skill',
            timestamp: 3,
            elapsed_ms: 2100,
            metadata: {
              tool: 'Skill',
              call_id: 'skill_1',
              display: {
                schema_version: 2,
                user_facing_name: 'pf finance manager',
                group: 'runtime',
                collapse_kind: 'default',
                result_kind: 'text',
                transparent_wrapper: false,
                render_grouped: false,
                hidden: false,
                state: 'success',
                label: null,
                capability_kind: 'skill',
                interaction_kind: 'none',
                activity_surface: 'work',
                result_surface: 'work',
              },
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    const timeline = within(screen.getByRole('region', { name: 'Work timeline' }))
    expect(screen.queryByText(/first chunk middle chunk last chunk/)).not.toBeInTheDocument()
    expect(screen.queryByText(/^last chunk$/)).not.toBeInTheDocument()
    expect(timeline.getByText('pf finance manager')).toBeInTheDocument()
  })

  it('keeps Working in the live header without an empty timeline for internal tools', () => {
    const { rerender } = render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Calling tool_search',
            timestamp: 1,
            elapsed_ms: 120,
            metadata: {
              tool: 'tool_search',
              display: {
                schema_version: 2,
                user_facing_name: 'Tool Search',
                group: 'runtime',
                collapse_kind: 'search',
                result_kind: 'text',
                transparent_wrapper: false,
                render_grouped: false,
                hidden: false,
                state: 'running',
                label: 'Searching the tool catalog',
                capability_kind: 'search',
                interaction_kind: 'none',
                activity_surface: 'work',
                result_surface: 'work',
              },
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    expect(screen.queryByRole('region', { name: 'Work timeline' })).not.toBeInTheDocument()
    const heading = screen.getByText('Working')
    expect(heading.closest('[data-thinking-summary]')).not.toBeNull()
    expect(screen.queryByText('Searching')).not.toBeInTheDocument()
    expect(screen.queryByText('Tool Search')).not.toBeInTheDocument()
    expect(screen.queryByText('the tool catalog')).not.toBeInTheDocument()
    expect(screen.queryByText('Calling tool_search')).not.toBeInTheDocument()
    const mounts = shimmerMountCount
    rerender(
      <ThinkingBlock
        steps={[]}
        startTime={0}
        isComplete={false}
        runTimeline={[{
          kind: 'work_activity',
          itemId: 'prepare',
          status: 'started',
          activityKey: 'assembling_context',
          metadata: {},
        }]}
      />
    )
    expect(screen.getByText('Assembling analysis context')).toBe(heading)
    expect(shimmerMountCount).toBe(mounts)
  })

  it('moves the shimmer to the latest tool and uses in-progress copy while the run is live', () => {
    render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Matched 1 skill',
            timestamp: 1,
            elapsed_ms: 4,
            metadata: { skills: ['goal-builder'] },
          },
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Loaded 2 tools, read 1 book',
            timestamp: 2,
            elapsed_ms: 8,
            metadata: { status: 'running' },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    expect(screen.queryByText('Working')).not.toBeInTheDocument()
    expect(screen.getByTestId('thinking-shimmer')).toHaveTextContent('Loading 2 tools, reading 1 book')
    expect(screen.getByRole('region', { name: 'Work timeline' })).toHaveTextContent(
      'Matched 1 skill'
    )
  })

  it('keeps asking count inline after the verb without a fixed verb column', () => {
    render(
      <ToolActivityRow
        isActive
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Asking 2 questions',
          metadata: { tool: 'ask_user_question', status: 'pending', questions: [{ question: 'Which account?' }, { question: 'Which category?' }] },
        }}
      />
    )

    const asking = screen.getByRole('button', { name: 'Asking 2 questions' })
    const count = within(asking).getByText('2')
    expect(count).toHaveClass('text-foreground')
    expect(asking).toHaveTextContent('Asking 2 questions')
    expect(count.parentElement).not.toHaveClass('w-14', 'w-20')
  })

  it('removes the active shimmer when the tool completes during a live turn', () => {
    shimmerMountCount = 0
    const { rerender } = render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Calling bookkeeping_suggest_defaults',
            timestamp: 1,
            elapsed_ms: 120,
            metadata: {
              tool: 'bookkeeping_suggest_defaults',
              display: {
                user_facing_name: 'Bookkeeping Suggest Defaults',
                group: 'proposal',
                collapse_kind: 'default',
                result_kind: 'text',
                transparent_wrapper: false,
                render_grouped: false,
                state: 'running',
                label: 'Calling Bookkeeping Suggest Defaults',
              },
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    expect(screen.getByTestId('thinking-shimmer')).toBeVisible()
    rerender(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Completed bookkeeping_suggest_defaults',
            timestamp: 2,
            elapsed_ms: 180,
            metadata: {
              tool: 'bookkeeping_suggest_defaults',
              summary:
                'Ledger habit: 1/1 similar rows used account 汇丰One(3197); category 餐饮 (1 hits). Strong default.',
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    expect(screen.queryByText('Working')).not.toBeInTheDocument()
    expect(screen.queryByTestId('thinking-shimmer')).not.toBeInTheDocument()
    expect(shimmerMountCount).toBe(1)
  })

  it('renders bookkeeping matches in the expanded executed row', async () => {
    const user = userEvent.setup()

    render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Completed bookkeeping_suggest_defaults',
            timestamp: 2,
            elapsed_ms: 180,
            metadata: {
              tool: 'bookkeeping_suggest_defaults',
              output: {
                summary:
                  'Ledger habit: 1/1 similar rows used account 汇丰One(3197); category 餐饮.',
                confidence: 'high',
                match_count: 1,
                match_basis: 'text_similarity',
                match_strategy: 'text_similarity',
                overall_score: 0.91,
                top_account_score: 0.93,
                top_category_score: 0.9,
                top_account_confidence: 'high',
                top_category_confidence: 'high',
                top_account: { id: 'account-1', name: '汇丰One(3197)', count: 1 },
                top_category: { id: 'category-1', name: '餐饮', path: '餐饮', count: 1 },
                suggested_title: '晚餐麦当劳',
                title_confidence: 'high',
                suggested_tags: ['Daily Expenses'],
                tag_confidence: 'high',
                candidate_source: 'recent_rows',
                matched_terms: ['麦当劳', '晚餐'],
                recent_matches: [
                  {
                    transaction_id: 'transaction-1',
                    description: '晚餐麦当劳',
                    amount: '58.00',
                    currency: 'HKD',
                    date: '2026-04-12',
                    source_account: '汇丰One(3197)',
                    category_path: '餐饮',
                  },
                ],
              },
              display: {
                schema_version: 2,
                user_facing_name: 'Transaction Match',
                group: 'proposal',
                collapse_kind: 'default',
                result_kind: 'table',
                transparent_wrapper: false,
                render_grouped: false,
                hidden: false,
                state: 'success',
                label: 'Found a strong recent match on 汇丰One(3197)',
                capability_kind: 'analysis',
                interaction_kind: 'none',
                activity_surface: 'work',
                result_surface: 'work',
              },
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Found a strong recent match on 汇丰One(3197)' }))

    const defaults = within(screen.getByRole('table', { name: 'Suggested transaction defaults' }))
    expect(defaults.getByRole('rowheader', { name: 'Account' })).toBeInTheDocument()
    expect(defaults.getByRole('rowheader', { name: 'Category' })).toBeInTheDocument()
    expect(defaults.getByRole('rowheader', { name: 'Title' })).toBeInTheDocument()
    expect(defaults.getByRole('rowheader', { name: 'Tags' })).toBeInTheDocument()

    const matches = within(screen.getByRole('table', { name: 'Recent transaction matches' }))
    expect(matches.getByRole('rowheader', { name: '晚餐麦当劳' })).toBeInTheDocument()
    expect(matches.getByText('2026-04-12')).toBeInTheDocument()
    expect(matches.getByText('汇丰One(3197)')).toBeInTheDocument()
    expect(matches.getByText('餐饮')).toBeInTheDocument()
    expect(matches.getByLabelText('58.00 HKD')).toBeInTheDocument()
    const diagnostics = within(screen.getByRole('table', { name: 'Transaction match diagnostics' }))
    expect(diagnostics.getByText('0.91')).toBeInTheDocument()
    expect(diagnostics.getByText('recent rows / text similarity')).toBeInTheDocument()
    expect(diagnostics.getByText('麦当劳, 晚餐')).toBeInTheDocument()
    expect(
      screen.getAllByText('Found a strong recent match on 汇丰One(3197)')
    ).toHaveLength(1)
  })

  it('renders matched skill ids in the expanded skill-discovery row', async () => {
    const user = userEvent.setup()

    render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Matched 2 skills',
            timestamp: 2,
            elapsed_ms: 40,
            metadata: {
              source: 'skill',
              skills: ['inv-stock-eval', 'fact-citation', 'fs-dcf-model'],
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    expect(screen.queryByTestId('thinking-shimmer')).not.toBeInTheDocument()
    expect(screen.getByText('Matched 2 skills')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Matched 2 skills' }))

    expect(screen.getByText('Skills')).toBeInTheDocument()
    expect(screen.getByText('inv-stock-eval')).toBeInTheDocument()
    expect(screen.getByText('fs-dcf-model')).toBeInTheDocument()
    expect(screen.queryByText('fact-citation')).not.toBeInTheDocument()
  })

  it('renders visible Skill loads as their own Learned rows and hides fact-citation', () => {
    const skillResultStep = (callId: string, friendlyName: string, timestamp: number) => ({
      type: 'log' as const,
      agent: 'orchestrator',
      action: 'Completed Skill',
      timestamp,
      elapsed_ms: 50,
      metadata: {
        tool: 'Skill',
        call_id: callId,
        display: {
          schema_version: 2,
          user_facing_name: friendlyName,
          group: 'runtime',
          collapse_kind: 'skill',
          result_kind: 'text',
          transparent_wrapper: false,
          render_grouped: false,
          hidden:
            friendlyName === 'fact citation & ref markers' ||
            friendlyName === 'hidden internal skill',
          state: 'success',
          label: null,
          capability_kind: 'skill',
          interaction_kind: 'none',
          activity_surface: 'work',
          result_surface: 'work',
        },
      },
    })

    render(
      <ThinkingBlock
        steps={[
          skillResultStep('call_1', 'fact citation & ref markers', 1),
          skillResultStep('call_2', 'pf finance manager', 2),
          skillResultStep('call_3', 'hidden internal skill', 3),
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    const timeline = within(screen.getByRole('region', { name: 'Work timeline' }))
    expect(timeline.queryByText('fact citation & ref markers')).not.toBeInTheDocument()
    expect(timeline.queryByText('hidden internal skill')).not.toBeInTheDocument()
    expect(timeline.getAllByText('pf finance manager').length).toBeGreaterThan(0)
  })

  it('uses completed verbs for both tools in a finished activity group', async () => {
    const user = userEvent.setup()
    const completedStep = (
      callId: string,
      toolName: string,
      friendlyName: string,
      capability: 'skill' | 'read'
    ) => ({
      type: 'log' as const,
      agent: 'orchestrator',
      action: `Completed ${toolName}`,
      metadata: {
        tool: toolName,
        call_id: callId,
        display: {
          schema_version: 2,
          user_facing_name: friendlyName,
          group: 'runtime',
          collapse_kind: 'default',
          result_kind: 'text',
          transparent_wrapper: false,
          render_grouped: false,
          hidden: false,
          state: 'success',
          label: null,
          capability_kind: capability,
          interaction_kind: 'none',
          activity_surface: 'work',
          result_surface: 'work',
        },
      },
    })

    render(
      <ThinkingBlock
        steps={[
          completedStep('read-call', 'Skill', 'Ledger book', 'read'),
          completedStep('skill-call', 'ledger_recent_spending_read', 'finance-manager', 'skill'),
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    const timeline = within(screen.getByRole('region', { name: 'Work timeline' }))
    await user.click(timeline.getByRole('button', { name: 'Skills' }))
    const readRow = timeline.getByText('Ledger book').parentElement?.parentElement
    expect(readRow?.firstElementChild).toHaveTextContent('Learned')
    expect(timeline.getByRole('button', { name: 'Skills', expanded: true })).toBeVisible()
  })

  it('does not price runs from a second frontend rate table', () => {
    render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Calling analysis_exec',
            timestamp: 1,
            elapsed_ms: 50,
            metadata: { tool: 'analysis_exec' },
          },
        ]}
        startTime={0}
        isComplete={true}
        completedDurationMs={1200}
      />
    )

    const header = screen.getByRole('button', { name: /Worked for 1s/ })
    expect(header).toHaveTextContent('Worked for 1s')
    expect(header.closest('[data-thinking-panel]')).toHaveClass('vestry-chat-working')
    expect(header).not.toHaveTextContent(/~\$0\.03/)
    expect(header).not.toHaveAttribute('title')
  })

  it('still dedupes duplicate rows for the same tool invocation (same call_id)', () => {
    const step = (timestamp: number) => ({
      type: 'log' as const,
      agent: 'orchestrator',
      action: 'Completed Skill',
      timestamp,
      elapsed_ms: 50,
      metadata: {
        tool: 'Skill',
        call_id: 'call_1',
        display: {
          schema_version: 2,
          user_facing_name: 'pf finance manager',
          group: 'runtime',
          collapse_kind: 'default',
          result_kind: 'text',
          transparent_wrapper: false,
          render_grouped: false,
          hidden: false,
          state: 'success',
          label: null,
          capability_kind: 'skill',
          interaction_kind: 'none',
          activity_surface: 'work',
          result_surface: 'work',
        },
      },
    })

    render(<ThinkingBlock steps={[step(1), step(2)]} startTime={0} isComplete={false} />)

    const timeline = within(screen.getByRole('region', { name: 'Work timeline' }))
    expect(timeline.getAllByText('pf finance manager')).toHaveLength(1)
  })

  it.each([true, false])('preserves two calls of the same legacy tool (recorded IDs %s)', async (recordedIds) => {
    const user = userEvent.setup()
    const step = (phase: 'Running' | 'Completed', id: string, summary?: string) => ({
      type: 'log' as const,
      agent: 'orchestrator',
      action: `${phase} lookup`,
      metadata: { tool: 'lookup', ...(recordedIds && { call_id: id }), ...(summary && { summary }) },
    })
    const started = [step('Running', 'first'), step('Running', 'second')]
    const first = step('Completed', 'first', 'First result')
    const second = step('Completed', 'second', 'Second result')
    const steps = [...started, ...(recordedIds ? [second, first, first] : [first, second])]
    render(<ThinkingBlock steps={steps} startTime={Date.now()} isComplete={false}
      renderRunItem={(item, context) => item.kind === 'tool' && (
        <span data-testid="recorded-call" data-active={context.isActive}>{item.details?.summary}</span>
      )} />)

    await user.click(screen.getByRole('button', { name: 'Work' }))
    const rows = screen.getAllByTestId('recorded-call')
    expect(rows.map(row => row.textContent)).toEqual(['First result', 'Second result'])
    expect(rows.every(row => row.dataset.active === 'false')).toBe(true)
  })

  it('does not activate a stored tool with no recorded phase', () => {
    render(<ThinkingBlock steps={[{
      type: 'log', agent: 'orchestrator', action: 'Account balances available',
      metadata: { tool: 'account_lookup', call_id: 'lookup', summary: 'Account balances' },
    }]} startTime={Date.now()} isComplete={false}
      renderRunItem={(item, context) => item.kind === 'tool' && (
        <span data-testid="stored-action" data-active={context.isActive} data-status={item.details?.status}>
          {item.step.action} · {item.details?.summary}
        </span>
      )} />)

    expect(screen.getByTestId('stored-action')).toHaveTextContent('Account balances available · Account balances')
    expect(screen.getByTestId('stored-action')).toHaveAttribute('data-status', 'unknown')
    expect(screen.getByTestId('stored-action')).toHaveAttribute('data-active', 'false')
  })

  it('removes a legacy start once the result identifies a housekeeping skill', () => {
    render(<ThinkingBlock steps={[
      { type: 'log', agent: 'orchestrator', action: 'Calling Skill', metadata: { tool: 'Skill', call_id: 'load' } },
      { type: 'log', agent: 'orchestrator', action: 'Completed Skill', metadata: {
        tool: 'Skill', call_id: 'load', output: { skill_id: 'citation' },
      } },
    ]} startTime={Date.now()} isComplete={false} />)

    expect(screen.getByText('Working')).toBeVisible()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})
