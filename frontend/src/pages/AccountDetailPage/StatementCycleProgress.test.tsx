import type { CreditCardStatementResponse } from '@/shared/api/generated/model/creditCardStatementResponse'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { StatementCycleProgress } from './StatementCycleProgress'

const statement = {
  account_id: 'card',
  cycle_start_date: '2026-09-14',
  closing_date: '2026-10-14',
  due_date: '2026-11-08',
  new_charges: 60,
  statement_balance: 900,
  settled_amount: 700,
  cash_paid_amount: 5,
  timeline_node_state: 'active',
  is_open: true,
  spending_progress: {
    as_of_date: '2026-09-16',
    period_day_count: 56,
    closing_day: 31,
    observed_day_count: 3,
    credit_limit: 1000,
    daily_spend: [10, 20, 30],
    cumulative_spend: [10, 30, 60],
    daily_payments: [0, 5, 0],
    cumulative_payments: [0, 5, 5],
    daily_statement_balances: [855, 870, 900],
    projected_cumulative_spend: Array.from({ length: 53 }, (_, i) => 60 + 15 * (i + 1)),
    projected_due_date_amount: 855,
    daily_average_amount: 20,
    exhaustion_day: null,
    exhaustion_date: null,
  },
} as CreditCardStatementResponse

describe('active statement cycle progress', () => {
  it('uses one Today tooltip for the current day across focus, keyboard and pointer', () => {
    const { container } = render(<StatementCycleProgress statement={statement} currency="HKD" />)
    const slider = screen.getByRole('slider')
    const svg = container.querySelector('svg.budget-progress-chart')!
    vi.spyOn(svg, 'getBoundingClientRect').mockReturnValue({
      left: 0, top: 0, right: 325, bottom: 200, width: 325, height: 200,
      x: 0, y: 0, toJSON: () => ({}),
    })
    fireEvent.focus(slider)
    expect(screen.getAllByRole('tooltip')).toHaveLength(1)
    expect(screen.getByRole('tooltip')).toHaveTextContent('Today')
    expect(screen.getByRole('tooltip')).not.toHaveTextContent('Sep 16')
    fireEvent.keyDown(slider, { key: 'ArrowLeft' })
    expect(screen.getByRole('tooltip')).toHaveTextContent('Sep 15')
    fireEvent.keyDown(slider, { key: 'ArrowRight' })
    expect(screen.getByRole('tooltip')).toHaveTextContent('Today')
    fireEvent.pointerMove(svg, { clientX: (2 / 55) * 325, clientY: 100 })
    expect(screen.getAllByRole('tooltip')).toHaveLength(1)
    expect(screen.getByRole('tooltip')).toHaveTextContent('Today')
    expect(svg.querySelector('title')).toBeNull()
    fireEvent.pointerLeave(svg)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
  })

  it('allows the pointer and keyboard to reach both date-axis edges', () => {
    const { container } = render(<StatementCycleProgress statement={statement} currency="HKD" />)
    const svg = container.querySelector('svg.budget-progress-chart')!
    vi.spyOn(svg, 'getBoundingClientRect').mockReturnValue({
      left: 50,
      top: 0,
      width: 650,
      height: 200,
      right: 700,
      bottom: 200,
      x: 50,
      y: 0,
      toJSON: () => ({}),
    })
    fireEvent.pointerMove(svg, { clientX: 50, clientY: 100 })
    expect(screen.getByRole('tooltip')).toHaveTextContent('Sep 14')
    expect(
      container.querySelector('svg.budget-progress-chart > .budget-progress-crosshair')
    ).toHaveAttribute('x1', '0')
    fireEvent.pointerMove(svg, { clientX: 700, clientY: 100 })
    expect(screen.getByRole('tooltip')).toHaveTextContent('Nov 8')
    expect(
      container.querySelector('svg.budget-progress-chart > .budget-progress-crosshair')
    ).toHaveAttribute('x1', '325')
    fireEvent.keyDown(screen.getByRole('slider'), { key: 'Home' })
    expect(
      container.querySelector('svg.budget-progress-chart > .budget-progress-crosshair')
    ).toHaveAttribute('x1', '0')
  })
  it('places a full-width payment action below the three legend rows', () => {
    const onMakePayment = vi.fn()
    const { container } = render(
      <StatementCycleProgress statement={statement} currency="HKD" onMakePayment={onMakePayment} />
    )
    const button = screen.getByRole('button', { name: 'Make a payment' })
    expect(button).toHaveClass('w-full')
    const legend = container.querySelector('.budget-progress-legend')!
    expect(legend.children).toHaveLength(3)
    expect(legend.nextElementSibling).toContainElement(button)
    fireEvent.click(button)
    expect(onMakePayment).toHaveBeenCalledOnce()
  })
  it('uses cycle dates across months and canonical charges rather than debt or payments', () => {
    const { container } = render(<StatementCycleProgress statement={statement} currency="HKD" />)
    expect(screen.getByText('Sep 14')).toBeInTheDocument()
    const start = screen.getByLabelText('Statement cycle')
    expect(start).toHaveTextContent('Sep 14 – Oct 14')
    expect(start.querySelector('line')).toHaveAttribute('x1', '0')
    expect(start.querySelector('line')).toHaveClass('budget-progress-crosshair')
    expect(start.querySelector('text')).toHaveAttribute('x', '10')
    expect(start.querySelector('text')).toHaveAttribute('y', '26')
    expect(screen.getByLabelText('Payment window')).toBeInTheDocument()
    expect(screen.getByText('Nov 8')).toBeInTheDocument()
    expect(container.querySelector('[data-series="budget"] dd')).toHaveTextContent('900 HKD')
    expect(screen.getByText('Statement amount')).toBeInTheDocument()
    expect(container.querySelector('[data-series="spent"] dd')).toHaveTextContent('60 HKD')
    expect(container.querySelector('[data-series="payment"] dd')).toHaveTextContent('5 HKD')
    expect(screen.getByLabelText('Payment as percentage of statement amount')).toHaveTextContent(
      '0.6%'
    )
    const chart = screen.getByRole('slider', { name: 'Statement cycle spending progress' })
    fireEvent.focus(chart)
    fireEvent.keyDown(chart, { key: 'End' })
    expect(chart).toHaveAttribute('aria-valuetext', expect.stringContaining('Nov 8.'))
    expect(screen.getByRole('tooltip')).toHaveTextContent('Nov 8')
    expect(screen.queryByText('Projection')).not.toBeInTheDocument()
    expect(container.querySelector('path.budget-progress-projected')).not.toBeInTheDocument()
  })

  it('shows historical statement balances and carries payment to Today without projecting', () => {
    const { container } = render(<StatementCycleProgress statement={statement} currency="HKD" />)
    const chart = screen.getByRole('slider')
    fireEvent.keyDown(chart, { key: 'Home' })
    expect(container.querySelector('[data-series="budget"] dd')).toHaveTextContent('855 HKD')
    expect(screen.getByLabelText('Payment as percentage of statement amount')).toHaveTextContent('0%')
    fireEvent.keyDown(chart, { key: 'ArrowRight' })
    expect(container.querySelector('[data-series="budget"] dd')).toHaveTextContent('870 HKD')
    expect(screen.getByLabelText('Payment as percentage of statement amount')).toHaveTextContent('0.6%')
    fireEvent.keyDown(chart, { key: 'ArrowRight' })
    expect(container.querySelector('[data-series="budget"] dd')).toHaveTextContent('900 HKD')
    fireEvent.keyDown(chart, { key: 'End' })
    expect(chart).toHaveAttribute(
      'aria-valuetext',
      expect.stringContaining('Statement amount 900')
    )
    expect(screen.getByLabelText('Payment as percentage of statement amount')).toHaveTextContent('—')
    const paymentPath = container.querySelector('path.budget-progress-payment')!.getAttribute('d')!
    const dot = screen.getByLabelText('Sep 16: Cumulative payment 5 HKD')
    expect(dot).toHaveAttribute('cx', `${(2 / 55) * 325}`)
    expect(dot).toHaveAttribute('data-endpoint', 'true')
    const coords = paymentPath.match(/-?\d*\.?\d+/g)!.map(Number)
    expect(coords.at(-2)).toBeCloseTo(Number(dot.getAttribute('cx')), 2)
  })

  it.each([875, 0, -100])('extends the latest %s reference horizontally to the final day', (amount) => {
    const { container } = render(
      <StatementCycleProgress
        statement={{
          ...statement,
          spending_progress: {
            ...statement.spending_progress!,
            daily_statement_balances: [855, 870, amount],
          },
        }}
        currency="HKD"
      />
    )
    const path = container.querySelector('path.budget-progress-budget')!.getAttribute('d')!
    // The final cubic segment must be horizontal all the way to the right edge.
    const segment = path.split('C').at(-1)!.match(/-?\d*\.?\d+/g)!.map(Number)
    expect(segment.at(-2)).toBe(325)
    expect(segment[1]).toBe(segment[3])
    expect(segment[3]).toBe(segment[5])
    fireEvent.keyDown(screen.getByRole('slider'), { key: 'End' })
    expect(container.querySelector('[data-series="budget"] dd')).toHaveTextContent(`${amount} HKD`)
  })

  it('stacks daily payment above same-day spending and keeps only the Today payment dot', () => {
    const { container } = render(<StatementCycleProgress statement={statement} currency="HKD" />)
    const stack = container.querySelector('[data-bar-day="2"]')!
    const blue = stack.querySelector('.budget-progress-bar')!.getAttribute('d')!
    const yellow = stack.querySelector('.budget-progress-payment-bar')!.getAttribute('d')!
    const blueCoords = blue.match(/-?\d*\.?\d+/g)!.map(Number)
    const yellowCoords = yellow.match(/-?\d*\.?\d+/g)!.map(Number)
    expect(yellowCoords[0]).toBe(blueCoords[0])
    expect(yellowCoords[1]).toBe(blueCoords[2])
    const spentHeight = blueCoords[1] - blueCoords[2]
    const paymentHeight = yellowCoords[1] - yellowCoords[4]
    expect(spentHeight / paymentHeight).toBeCloseTo(4)
    expect(container.querySelectorAll('.budget-progress-payment-dot')).toHaveLength(1)
    expect(container.querySelectorAll('.budget-progress-payment-bar')).toHaveLength(1)
  })

  it('shows actual payments in the grace period without changing actual charges', () => {
    const { container } = render(
      <StatementCycleProgress
        statement={{
          ...statement,
          is_open: false,
          cash_paid_amount: 300,
          spending_progress: {
            ...statement.spending_progress!,
            as_of_date: '2026-10-16',
            daily_payments: Array.from({ length: 33 }, (_, i) =>
              i === 14 ? 100 : i === 32 ? 200 : 0
            ),
            cumulative_payments: Array.from({ length: 33 }, (_, i) =>
              i < 14 ? 0 : i < 32 ? 100 : 300
            ),
            observed_day_count: 31,
            daily_spend: [60, ...Array(30).fill(0)],
            daily_statement_balances: Array(31).fill(900),
            cumulative_spend: Array(31).fill(60),
            projected_cumulative_spend: Array.from({ length: 25 }, (_, i) => 60 + 2 * (i + 1)),
            projected_due_date_amount: 110,
          },
        }}
        currency="HKD"
      />
    )
    expect(container.querySelector('[data-series="payment"] dd')).toHaveTextContent('300 HKD')
    expect(container.querySelector('path.budget-progress-payment')).toBeInTheDocument()
    expect(screen.getByLabelText('Sep 28: Payment 100 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('Oct 16: Payment 200 HKD')).toBeInTheDocument()
    expect(container.querySelectorAll('.budget-progress-payment-bar')).toHaveLength(2)
    expect(container.querySelectorAll('.budget-progress-payment-dot')).toHaveLength(1)
    expect(container.querySelector('[data-series="spent"] dd')).toHaveTextContent('60 HKD')
    const chart = screen.getByRole('slider')
    expect(
      container.querySelector('.budget-progress-milestone[data-kind="today"]')
    ).toHaveAttribute('transform', `translate(${(32 / 55) * 325 - 4} 171) scale(0.5)`)
    expect(container.querySelector('.budget-progress-dot')).toHaveAttribute(
      'cx',
      `${(30 / 55) * 325}`
    )
    expect(
      container.querySelector('.budget-progress-payment-dot[data-endpoint="true"]')
    ).toHaveAttribute('cx', `${(32 / 55) * 325}`)
    fireEvent.keyDown(chart, { key: 'Home' })
    for (let i = 1; i < 15; i++) fireEvent.keyDown(chart, { key: 'ArrowRight' })
    expect(screen.getByRole('tooltip')).toHaveTextContent('Sep 28')
    expect(screen.getByLabelText('Daily payment')).toHaveTextContent('Payment100 HKD')
    for (let i = 15; i < 33; i++) fireEvent.keyDown(chart, { key: 'ArrowRight' })
    expect(screen.getByLabelText('Daily payment')).toHaveTextContent('Payment200 HKD')
    fireEvent.keyDown(chart, { key: 'End' })
    expect(container.querySelector('[data-series="budget"] dd')).toHaveTextContent('900 HKD')
  })

  it.each([0, -100])(
    'does not invent a payment percentage for a %s statement balance',
    (balance) => {
      const { container } = render(
        <StatementCycleProgress
          statement={{
            ...statement,
            statement_balance: balance,
            spending_progress: {
              ...statement.spending_progress!,
              daily_statement_balances: [null, -50, balance],
            },
          }}
          currency="HKD"
        />
      )
      expect(screen.getByLabelText('Payment as percentage of statement amount')).toHaveTextContent(
        '—'
      )
      const reference = container.querySelector('path.budget-progress-budget')!
      expect(reference.getAttribute('d')).not.toContain('NaN')
      fireEvent.keyDown(screen.getByRole('slider'), { key: 'Home' })
      expect(screen.getByRole('slider')).toHaveAttribute(
        'aria-valuetext',
        expect.stringContaining('Statement amount unavailable')
      )
    }
  )

  it('shows the next open cycle chart without a payment action', () => {
    render(
      <StatementCycleProgress
        statement={{ ...statement, timeline_node_state: 'pending' }}
        currency="HKD"
      />
    )
    expect(screen.getByRole('slider', { name: 'Statement cycle spending progress' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Make a payment' })).not.toBeInTheDocument()
  })

  it.each(['pending', 'inactive'] as const)(
    'hides the chart for a non-active issued %s statement',
    (state) => {
      const { container } = render(
        <StatementCycleProgress
          statement={{ ...statement, timeline_node_state: state, is_open: false }}
          currency="HKD"
        />
      )
      expect(container).toBeEmptyDOMElement()
    }
  )
})
