import {act, render, screen, within, waitFor} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {it, expect, vi} from 'vitest'
import {AnalysisActivity} from '../AnalysisActivity'
import {ChatScrollLayoutProvider} from '../ChatScrollLayoutContext'

it.each([['gte','lte'], ['ge','le']])('renders completed activity with inclusive date predicates %s/%s', (lower, upper) => {
  render(<AnalysisActivity isActive={false} details={{
    status: 'success', arguments: {cmd: 'python report.py'},
    output: {status: 'completed', vql_activity: [{
      operation: 'query', completed: true,
      queries: [{name: 'ledger', domain: 'transaction'}],
      views: [{name: 'november', source: 'ledger', where: [
        {field: 'transaction_date', op: lower, value: '2026-11-01'},
        {field: 'transaction_date', op: upper, value: '2026-11-30'},
      ]}],
      outputs: ['november'],
    }]},
  }}/>)
  expect(screen.getByRole('button', {name: 'Queried Transactions'})).toBeVisible()
})

it('does not infer a completed VQL query from an attempted target or stdout', () => {
  render(<AnalysisActivity isActive={false} details={{status:'success',
    arguments:{cmd:'python report.py'},
    output:{status:'failed',exit_code:1,vql_activity:[{operation:'query',targets:['budget.definition']}],
      stdout:{text:'rows 46'},stderr:{text:'TypeError: unsupported format string'}},
  }}/>)
  expect(screen.getByRole('button',{name:'Failed command'})).toBeInTheDocument()
  expect(screen.queryByText(/Failed .*Budgets/)).not.toBeInTheDocument()
})

it.each(['failed', 'cancelled'] as const)('retains confirmed reads when the report is %s', (status) => {
  render(<AnalysisActivity isActive={false} details={{status:'error',
    arguments:{cmd:'python report.py'},
    output:{status, vql_activity:[
      {operation:'query',completed:true,queries:[{name:'tx',domain:'transaction'}]},
      {operation:'write',completed:false,targets:['payment.pay_statement']},
    ]},
  }}/>)
  const outcome = status === 'failed' ? 'failed' : 'stopped'
  expect(screen.getByRole('button', {name:`Queried Transactions, command ${outcome}`})).toBeVisible()
})

it('uses a saved receipt to identify completed work in an older failed command', () => {
  render(<AnalysisActivity isActive={false} details={{status:'error',
    arguments:{cmd:'python report.py'},
    output:{status:'failed', vql_activity:[{operation:'write',targets:['payment.pay_statement']}],
      ledger_results:[{result:{protocol:'vql/1', items:{
        balance:{relation:{domain:'financial',view:'balance'}},
      }}}]},
  }}/>)
  expect(screen.getByRole('button', {name:'Queried Balance, command failed'})).toBeVisible()
})

it('shows calculation names and values without expression text or the generated shell wrapper', async () => {
  const user = userEvent.setup()
  render(<AnalysisActivity isActive={false} details={{status:'success',arguments:{values:[{key:'total',label:'Total',expression:'2 + 3'}]},output:{status:'succeeded',command:'printf generated-internal-json',values:[{key:'total',value:5,unit:'items'}],ledger_results:[{operation:'sql',committed:true,statements:['SELECT amount FROM transactions'],row_count:1,rows:[{amount:'42',currency:'HKD'}]}]}}}/> )
  await user.click(screen.getByRole('button',{name:'Calculated Total'}))
  await waitFor(() => expect(screen.getByText('5 items')).toBeVisible())
  expect(screen.queryByText('2 + 3')).not.toBeInTheDocument()
  expect(screen.getByText('5 items').parentElement).toContainElement(within(screen.getByLabelText('Calculations')).getByText('Total'))
  expect(screen.queryByText(/generated-internal-json/)).not.toBeInTheDocument()
  expect(screen.getByText('SELECT amount FROM transactions')).toBeVisible()
  const table = within(screen.getByRole('table',{name:'Ledger query results'}))
  expect(table.getByText('42')).toBeVisible()
})

it('reads only the visible rows when opening a large saved result', async () => {
  const user = userEvent.setup()
  const rows = Array.from({ length: 21 }, (_, amount) => ({ amount }))
  Object.defineProperty(rows, 20, { get() { throw Error('read past the preview') } })
  render(<AnalysisActivity isActive={false} details={{
    status: 'success',
    arguments: { values: [{ key: 'total', label: 'Total' }] },
    output: { status: 'succeeded', ledger_results: [{ rows }] },
  }} />)
  await user.click(screen.getByRole('button', { name: 'Calculated Total' }))
  const table = within(await screen.findByRole('table', { name: 'Ledger query results' }))
  expect(table.getAllByRole('row')).toHaveLength(21) // Header and twenty data rows.
  await waitFor(() => expect(table.getByText('19')).toBeVisible())
  expect(screen.getByText('Showing first 20 rows')).toBeVisible()
})

it('keeps concrete recipe titles and does not read ledger rows while collapsed', async () => {
  const user = userEvent.setup()
  let ledgerReads = 0
  const output = {status:'succeeded', values:[{key:'share',value:'26.20694905720855101408916769',unit:'percent'}],
    get ledger_results() { ledgerReads++; return [] },
  }
  render(<AnalysisActivity isActive={false} details={{status:'success',
    arguments:{values:[{key:'share',label:'旅行分类支出占比',expression:'26.20694905720855101408916769'}, {key:'total',label:'行程支出',expression:'42'}]},output}}/>)
  expect(screen.getByRole('button',{name:'Calculated 旅行分类支出占比, 行程支出'})).toBeInTheDocument()
  expect(ledgerReads).toBe(0)
  expect(screen.queryByLabelText('Calculations')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button'))
  await waitFor(() => expect(screen.getByText('26.21%')).toBeVisible())
  expect(ledgerReads).toBe(1)
})

it('shows the ledger cause and preserves Python stderr for inspection', async () => {
  const user = userEvent.setup()
  const message = 'Invalid VQL plan: A Query belongs inside Program.queries[].'
  const stderr = 'Traceback (most recent call last):\nledger_client.VQLError: ' + message
  render(<AnalysisActivity isActive={false} details={{
    status: 'error', arguments: { cmd: 'python review.py' },
    output: { status: 'failed', ledger_errors: [{ message }], stderr: { text: stderr, diagnostic_text: '' } },
  }} />)
  await user.click(screen.getByRole('button'))
  await waitFor(() => expect(screen.getByText(message)).toBeVisible())
  const raw = screen.getByText(/Traceback/)
  expect(raw).not.toBeVisible()
  await user.click(screen.getByText('Command stderr'))
  expect(raw).toBeVisible()
})

it('keeps a later Python failure visible after a handled ledger error', async () => {
  const user = userEvent.setup()
  render(<AnalysisActivity isActive={false} details={{
    status: 'error', arguments: { cmd: 'python review.py' },
    output: { status: 'failed', ledger_errors: [{ message: 'Invalid VQL plan' }],
      stderr: { text: 'SomeOtherVQLError: Invalid VQL plan' } },
  }} />)
  await user.click(screen.getByRole('button'))
  await waitFor(() => expect(screen.getByText(/SomeOtherVQLError: Invalid VQL plan/)).toBeVisible())
  expect(screen.queryByText('Command stderr')).toBeNull()
})

it('keeps the command output when reopening a result during its collapse', async () => {
  const user = userEvent.setup()
  const coordinator = {beginLayoutChange: vi.fn(), finishLayoutChange: vi.fn()}
  render(<ChatScrollLayoutProvider coordinator={coordinator}>
    <AnalysisActivity isActive={false} details={{status: 'success', arguments: {cmd: 'python report.py'},
      output: {status: 'completed', stdout: {text: 'report ready'}}}} />
  </ChatScrollLayoutProvider>)
  const toggle = screen.getByRole('button')
  await user.click(toggle)
  const output = await screen.findByText('report ready')
  const panel = document.getElementById(toggle.getAttribute('aria-controls')!)!
  const settle: Array<() => void> = []
  Object.defineProperty(panel, 'getAnimations', {value: () => [
    {finished: new Promise<void>(resolve => settle.push(resolve))},
  ]})

  await user.click(toggle)
  expect(panel).toHaveAttribute('inert')
  await user.click(toggle)
  expect(panel).not.toHaveAttribute('inert')
  const [finishClose, finishOpen] = settle
  await act(async () => finishClose())
  expect(screen.getByText('report ready')).toBe(output)
  expect(coordinator.finishLayoutChange).toHaveBeenCalledTimes(1)
  await act(async () => finishOpen())
  expect(coordinator.finishLayoutChange).toHaveBeenCalledTimes(2)
})


it('renders a multiline Python command with its output in the native terminal', async () => {
  const command = "python3 - <<'PY'\nprint(2 + 3)\nPY"
  render(<AnalysisActivity isActive={false} details={{status: 'success', arguments: {cmd: command},
    output: {status: 'succeeded', exit_code: 0, stdout: {text: '5'}}}} />)
  await userEvent.click(screen.getByRole('button', {name: 'Ran python3'}))
  const block = screen.getByText('print(2 + 3)', {exact: false, selector: '.cw-terminal-command code span'})
    .closest('.cw-terminal-block')!
  expect(block.querySelector('.cw-terminal-command code')?.textContent).toBe(command)
  expect(block.querySelector('.cw-terminal-output')).toHaveTextContent('5')
  expect(block.querySelector('.cw-terminal-footer')).toHaveTextContent('Success')
  expect(screen.queryByRole('table')).toBeNull()
})

it('shows a command rejection from the call receipt once, inside the terminal', async () => {
  const user = userEvent.setup()
  render(<AnalysisActivity isActive={false} details={{status: 'error', arguments: {cmd: 'sleep 30'},
    error: {message: 'Command rejected'}}}/>)
  await user.click(screen.getByRole('button', {name: 'Failed sleep 30'}))
  const command = screen.getByLabelText('$ sleep 30')
  const terminal = command.closest('.cw-terminal-block')!
  expect(command).toBeVisible()
  expect(command.closest('table')).toBeNull()
  expect(terminal.querySelector('.cw-terminal-output')).toHaveTextContent('Command rejected')
  expect(terminal.querySelector('.cw-terminal-footer')).toHaveTextContent('Exit code unknown')
  expect(screen.getAllByText('Command rejected')).toHaveLength(1)
})
