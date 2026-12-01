import { Box, Text, useApp, useInput } from 'ink'
import type { components } from '@vestry/runtime-contracts/openapi'
import TextInput from 'ink-text-input'
import type React from 'react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { positiveDecimal, reviewBooking, type BookingDraft, type BookingReview } from './booking'
import type { ApiClient } from '../api/client'
import { StatusBar } from '../components/StatusBar'
import { formatAmount, renderTransactionRows } from '../components/TransactionTable'
import { theme } from '../theme'
import { type UserTimezoneResponse, dateKeyInTimezone } from '../timezone'

interface LedgerInfo {
  id: string
  name: string
  reporting_currency: string
}

interface LogEntry {
  id: number
  text: string
}

interface SlashCommand {
  command: '/book' | '/query' | '/help' | '/exit'
  description: string
  template: string
}

interface VestryInkAppProps {
  api: ApiClient
  initialCommand?: string
}

const SLASH_COMMANDS: SlashCommand[] = [
  {
    command: '/book',
    description: 'Quick-add transaction',
    template: '/book ',
  },
  {
    command: '/query',
    description: 'Query transactions',
    template: '/query week',
  },
  { command: '/help', description: 'Show command help', template: '/help' },
  { command: '/exit', description: 'Exit terminal', template: '/exit' },
]

function computeRange(
  scope: string,
  timezone: string
): { start: string; end: string; label: string } {
  const today = dateKeyInTimezone(new Date(), timezone)
  const [year, month, day] = today.split('-').map(Number)
  const now = new Date(Date.UTC(year, month - 1, day))
  const normalized = scope.trim().toLowerCase()
  if (normalized === 'today') {
    return { start: today, end: today, label: 'today' }
  }
  if (normalized === 'week') {
    const monday = new Date(now)
    const day = monday.getDay()
    const diff = day === 0 ? 6 : day - 1
    monday.setDate(monday.getDate() - diff)
    return {
      start: monday.toISOString().slice(0, 10),
      end: today,
      label: 'week',
    }
  }
  return {
    start: `${year}-${String(month).padStart(2, '0')}-01`,
    end: today,
    label: 'month',
  }
}

export function VestryInkApp({ api, initialCommand }: VestryInkAppProps): React.JSX.Element {
  const { exit } = useApp()

  const [input, setInput] = useState('')
  const [logs, setLogs] = useState<LogEntry[]>([])
  const [busy, setBusy] = useState(false)

  const [ledgers, setLedgers] = useState<LedgerInfo[]>([])
  const [ledgerId, setLedgerId] = useState<string | null>(null)
  const [ledgerName, setLedgerName] = useState('Loading...')
  const [ledgerCurrency, setLedgerCurrency] = useState('—')
  const [connected, setConnected] = useState(true)
  const [profileTimezone, setProfileTimezone] = useState<string | null>(null)

  const [needLedgerSelect, setNeedLedgerSelect] = useState(false)
  const [ledgerSelectionIndex, setLedgerSelectionIndex] = useState(0)

  const [pendingBooking, setPendingBooking] = useState<BookingReview | null>(null)
  const [slashSelection, setSlashSelection] = useState(0)
  const [commandPrefix, setCommandPrefix] = useState('')

  const logIdRef = useRef(0)
  const version = useMemo(() => 'v0.1.0', [])

  const appendLine = useCallback((text: string) => {
    logIdRef.current += 1
    setLogs((prev) => [...prev, { id: logIdRef.current, text }].slice(-120))
  }, [])

  const selectLedger = useCallback(
    (ledger: LedgerInfo) => {
      setLedgerId(ledger.id)
      setLedgerName(ledger.name)
      setLedgerCurrency(ledger.reporting_currency)
      setNeedLedgerSelect(false)
      appendLine(theme.success(`Using ledger: ${ledger.name}`))
    },
    [appendLine]
  )

  const slashMenu = useMemo(() => {
    if (commandPrefix) return [] as SlashCommand[]
    const trimmed = input.trimStart()
    if (!trimmed.startsWith('/')) return [] as SlashCommand[]

    const commandToken = trimmed.split(/\s+/)[0] ?? '/'
    const query = commandToken.slice(1).toLowerCase()
    const filtered = SLASH_COMMANDS.filter((item) =>
      item.command.slice(1).toLowerCase().includes(query)
    )

    return filtered.length > 0 ? filtered : SLASH_COMMANDS
  }, [commandPrefix, input])

  const slashMenuVisible =
    commandPrefix.length === 0 &&
    input.trimStart().startsWith('/') &&
    slashMenu.length > 0 &&
    !needLedgerSelect &&
    pendingBooking === null

  useEffect(() => {
    if (slashSelection >= slashMenu.length) {
      setSlashSelection(0)
    }
  }, [slashMenu.length, slashSelection])

  const applySlashSelection = useCallback((command: SlashCommand) => {
    setCommandPrefix(`${command.command} `)
    setInput('')
  }, [])

  useInput((_value, key) => {
    if (needLedgerSelect && ledgers.length > 0) {
      if (key.upArrow) {
        setLedgerSelectionIndex((prev) => (prev <= 0 ? ledgers.length - 1 : prev - 1))
        return
      }
      if (key.downArrow) {
        setLedgerSelectionIndex((prev) => (prev + 1) % ledgers.length)
        return
      }
      if (key.return) {
        const selected = ledgers[ledgerSelectionIndex]
        if (selected) {
          selectLedger(selected)
          setInput('')
        }
      }
      return
    }

    if (key.escape) {
      if (commandPrefix) {
        setCommandPrefix('')
        setInput('')
        return
      }
    }

    if (key.backspace && commandPrefix && input.length === 0) {
      setCommandPrefix('')
      return
    }

    if (slashMenuVisible) {
      if (key.upArrow) {
        setSlashSelection((prev) => (prev <= 0 ? slashMenu.length - 1 : prev - 1))
        return
      }
      if (key.downArrow) {
        setSlashSelection((prev) => (prev + 1) % slashMenu.length)
        return
      }
      if (key.tab) {
        const selected = slashMenu[slashSelection] ?? slashMenu[0]
        if (selected) {
          applySlashSelection(selected)
          return
        }
      }
    }
  })

  const loadLedgers = useCallback(async () => {
    try {
      const payload = (await api.get('/ledgers')) as { items?: LedgerInfo[] }
      const items = payload.items ?? []

      setConnected(true)
      setLedgers(items)

      if (items.length === 0) {
        setLedgerName('No Ledger')
        appendLine(
          theme.error('No ledgers found. Create one with `vestry ledger create --name ...`.')
        )
        return
      }

      if (items.length === 1) {
        selectLedger(items[0])
        return
      }

      setNeedLedgerSelect(true)
      setLedgerSelectionIndex(0)
      setLedgerName('Select Ledger')
      appendLine(theme.primary('Multiple ledgers detected. Use ↑/↓ and Enter to select.'))
    } catch (error) {
      setConnected(false)
      setLedgerName('Offline')
      setLedgerCurrency('--')
      appendLine(theme.error(`Failed to load ledgers: ${String(error)}`))
    }
  }, [api, appendLine, selectLedger])

  const runQuery = useCallback(
    async (scopeRaw: string) => {
      if (!ledgerId) {
        appendLine(theme.error('Select a ledger first.'))
        return
      }

      if (!profileTimezone) {
        appendLine(theme.error('User profile timezone is unavailable.'))
        return
      }
      const { start, end, label } = computeRange(scopeRaw || 'month', profileTimezone)
      setBusy(true)
      appendLine(theme.muted(`Querying ${label} transactions...`))

      try {
        const payload = (await api.get('/transactions/list', {
          query: {
            page: 1,
            limit: 200,
            start_date: start,
            end_date: end,
            ledger_id: ledgerId,
          },
        })) as {
          transactions?: Record<string, unknown>[]
          total?: number
        }

        const txs = (payload.transactions ?? []).map((tx) => ({
          id: String(tx.id ?? ''),
          date: String(tx.date ?? tx.transaction_date ?? ''),
          type: String(tx.type ?? tx.transaction_type ?? ''),
          amount: Number(tx.amount ?? 0),
          amountBase: Number(tx.amount_base ?? 0),
          currency: String(tx.currency ?? ledgerCurrency),
          description: String(tx.description ?? ''),
        }))

        if (txs.length === 0) {
          appendLine(theme.muted(`No transactions found for ${label}.`))
          return
        }

        for (const row of renderTransactionRows(txs)) {
          appendLine(theme.text(row))
        }

        let income = 0
        let expense = 0
        let transfer = 0
        for (const tx of txs) {
          const t = tx.type.toLowerCase()
          if (t === 'income' || t === 'deposit') income += tx.amountBase
          else if (t === 'expense' || t === 'withdrawal') expense += tx.amountBase
          else if (t === 'transfer') transfer += tx.amountBase
        }

        const net = income - expense
        appendLine(theme.muted(`Rows: ${payload.total ?? txs.length}`))
        appendLine(
          `${theme.error(`EXPENSE ${formatAmount(expense, ledgerCurrency)}`)}    ${theme.success(`INCOME ${formatAmount(income, ledgerCurrency)}`)}    ${
            net >= 0
              ? theme.success(`NET ${formatAmount(net, ledgerCurrency)}`)
              : theme.error(`NET ${formatAmount(net, ledgerCurrency)}`)
          }    ${theme.muted(`TRANSFER ${formatAmount(transfer, ledgerCurrency)}`)}`
        )
      } catch (error) {
        appendLine(theme.error(`Query failed: ${String(error)}`))
      } finally {
        setBusy(false)
      }
    },
    [api, appendLine, ledgerCurrency, ledgerId, profileTimezone]
  )

  const presentBooking = useCallback(
    (draft: BookingDraft) => {
      const review = reviewBooking(draft)
      setPendingBooking(review)
      if (review.kind === 'source' || review.kind === 'destination') {
        appendLine(theme.primary(`Choose the ${review.kind} account by number, or type cancel:`))
        for (const [index, account] of review.choices.entries())
          appendLine(theme.muted(`  ${index + 1}. ${account.name} [${account.currency_code}]`))
      } else if (review.kind === 'settlement') {
        appendLine(
          theme.primary(`Enter the amount received in ${review.currency}, or type cancel.`)
        )
      } else if (review.kind === 'confirm') {
        const { payload, source, destination, category } = review
        appendLine(theme.panelTitle('Transaction Preview'))
        appendLine(theme.muted(`  Ledger: ${ledgerName}`))
        appendLine(theme.muted(`  Type: ${payload.type}`))
        appendLine(theme.muted(`  Amount: ${payload.currency} ${payload.amount}`))
        appendLine(theme.muted(`  Description: ${payload.description}`))
        appendLine(theme.muted(`  Account: ${source.name} [${source.currency_code}]`))
        if (destination)
          appendLine(theme.muted(`  To: ${destination.name} [${destination.currency_code}]`))
        if (payload.settled_amount)
          appendLine(
            theme.muted(`  Received: ${payload.settled_currency} ${payload.settled_amount}`)
          )
        appendLine(theme.muted(`  Category: ${category ?? '-'}`))
        appendLine(theme.muted(`  Date: ${payload.date}`))
        if (draft.parsed.issues?.includes('payment_status_unknown'))
          appendLine(theme.muted('Payment status unknown. Confirm only if the payment completed.'))
        appendLine(theme.primary('Confirm booking? (y/n)'))
      }
    },
    [appendLine, ledgerName]
  )

  const runBook = useCallback(
    async (text: string) => {
      if (!ledgerId) {
        appendLine(theme.error('Select a ledger first.'))
        return
      }
      if (!profileTimezone) {
        appendLine(theme.error('User profile timezone is unavailable.'))
        return
      }

      setBusy(true)
      appendLine(theme.muted(`Parsing: ${text}`))

      try {
        const [accountData, categoryData] = await Promise.all([
          api.get('/transactions/accounts/all') as Promise<
            components['schemas']['AllAccountsResponse']
          >,
          api.get('/categories') as Promise<components['schemas']['CategoryListResponse']>,
        ])
        const { accounts } = accountData
        const context: components['schemas']['TransactionParseContext'] = {
          accounts: accounts.map(({ id, name, currency_code, card_last4 }) => ({
            id,
            name,
            currency: currency_code,
            card_last4,
          })),
          categories: categoryData.items.flatMap(({ id, name, full_path, type, archived_at }) =>
            !archived_at && (type === 'expense' || type === 'income')
              ? [{ id, name, full_path, type }]
              : []
          ),
          default_currency: ledgerCurrency,
          timezone: profileTimezone,
          as_of: dateKeyInTimezone(new Date(), profileTimezone),
        }
        const parsed = (await api.post('/transactions/parse', {
          body: { text, context },
        })) as components['schemas']['TransactionParseResponse']
        presentBooking({ parsed, accounts })
      } catch (error) {
        appendLine(theme.error(`Book parse failed: ${String(error)}`))
      } finally {
        setBusy(false)
      }
    },
    [api, appendLine, ledgerCurrency, ledgerId, presentBooking, profileTimezone]
  )

  const handleBookingConfirmation = useCallback(
    async (answer: string) => {
      const pending = pendingBooking
      if (!pending) return

      const normalized = answer.trim().toLowerCase()
      if (['n', 'no', 'cancel'].includes(normalized)) {
        setPendingBooking(null)
        appendLine(theme.muted('Booking cancelled.'))
        return
      }
      if (pending.kind === 'source' || pending.kind === 'destination') {
        const selected = /^\d+$/.test(normalized) && pending.choices[Number(normalized) - 1]
        if (!selected) {
          appendLine(theme.muted('Enter one of the listed account numbers, or cancel.'))
          return
        }
        const field = pending.kind === 'source' ? 'source_account_id' : 'destination_account_id'
        try {
          presentBooking({
            ...pending.draft,
            parsed: { ...pending.draft.parsed, [field]: selected.id },
          })
        } catch (error) {
          setPendingBooking(null)
          appendLine(theme.error(String(error)))
        }
        return
      }
      if (pending.kind === 'settlement') {
        if (!positiveDecimal(normalized)) {
          appendLine(theme.muted(`Enter a positive amount in ${pending.currency}, or cancel.`))
          return
        }
        presentBooking({ ...pending.draft, receivedAmount: normalized })
        return
      }
      if (pending.kind !== 'confirm' || !['y', 'yes'].includes(normalized)) {
        appendLine(theme.muted('Please answer with y or n.'))
        return
      }
      setBusy(true)
      try {
        await api.post('/transactions', { body: pending.payload })
        appendLine(
          `${theme.success('✓ booked')}` +
            ` ${pending.payload.description} ${pending.payload.currency} ${pending.payload.amount}`
        )
      } catch (error) {
        appendLine(theme.error(`Create failed: ${String(error)}`))
      } finally {
        setPendingBooking(null)
        setBusy(false)
      }
    },
    [api, appendLine, pendingBooking, presentBooking]
  )

  const runCommand = useCallback(
    async (line: string) => {
      const trimmed = line.trim()
      if (!trimmed) return

      appendLine(theme.dim(`> ${trimmed}`))

      if (needLedgerSelect) {
        const idx = Number.parseInt(trimmed, 10)
        if (Number.isNaN(idx) || idx < 1 || idx > ledgers.length) {
          appendLine(theme.error('Invalid ledger index. Use ↑/↓ + Enter, or input a valid number.'))
          return
        }
        const selected = ledgers[idx - 1]
        if (selected) {
          selectLedger(selected)
        }
        return
      }

      if (pendingBooking) {
        await handleBookingConfirmation(trimmed)
        return
      }

      if (trimmed.startsWith('/')) {
        const [command, ...restParts] = trimmed.split(/\s+/)
        const rest = restParts.join(' ').trim()

        if (command === '/help') {
          appendLine(theme.panelTitle('Commands'))
          appendLine(theme.muted('  /book <desc> [amount]      Quick-add transaction'))
          appendLine(theme.muted('  /query [today|week|month]  Query transactions'))
          appendLine(theme.muted('  /help                      Show help'))
          appendLine(theme.muted('  /exit                      Quit terminal'))
          return
        }

        if (command === '/exit' || command === '/quit') {
          exit()
          return
        }

        if (command === '/query') {
          await runQuery(rest || 'month')
          return
        }

        if (command === '/book') {
          if (!rest) {
            appendLine(theme.error('Usage: /book <description> [amount]'))
            return
          }
          await runBook(rest)
          return
        }

        appendLine(theme.error(`Unknown command: ${command}`))
        return
      }

      await runBook(trimmed)
    },
    [
      appendLine,
      exit,
      handleBookingConfirmation,
      ledgers,
      needLedgerSelect,
      pendingBooking,
      runBook,
      runQuery,
      selectLedger,
    ]
  )

  useEffect(() => {
    appendLine(theme.panelTitle('VESTRY TERMINAL'))
    appendLine(theme.muted('Type /help. Press / to open command menu.'))
    void loadLedgers()
    void api
      .get('/auth/me')
      .then((value) => {
        const timezone = (value as UserTimezoneResponse).timezone?.trim()
        if (timezone) setProfileTimezone(timezone)
      })
      .catch((error) =>
        appendLine(theme.error(`Failed to load profile timezone: ${String(error)}`))
      )
  }, [api, appendLine, loadLedgers])

  const initialInput = useRef(initialCommand)
  useEffect(() => {
    const command = initialInput.current
    if (!command) return
    if (!['/help', '/quit', '/exit'].includes(command.trim()) && (!ledgerId || !profileTimezone))
      return
    initialInput.current = undefined
    void runCommand(command)
  }, [ledgerId, profileTimezone, runCommand])

  return (
    <Box flexDirection="column">
      <StatusBar
        ledgerName={ledgerName}
        currency={ledgerCurrency}
        connected={connected}
        version={version}
        dateKey={profileTimezone ? dateKeyInTimezone(new Date(), profileTimezone) : '---- -- --'}
      />

      <Box
        borderStyle="single"
        borderColor={theme.panel}
        flexDirection="column"
        marginTop={1}
        paddingX={1}
      >
        <Text>{theme.panelTitle('OUTPUT')}</Text>
        {logs.map((entry, idx) => (
          <Text key={`${entry.id}-${idx}`}>{entry.text}</Text>
        ))}
      </Box>

      {needLedgerSelect && (
        <Box
          borderStyle="single"
          borderColor={theme.panel}
          flexDirection="column"
          marginTop={1}
          paddingX={1}
        >
          <Text>{theme.panelTitle('LEDGER PICKER')}</Text>
          {ledgers.map((ledger, idx) => {
            const row = `${idx + 1}. ${ledger.name} [${ledger.reporting_currency}]`
            return (
              <Text key={`${ledger.id}-${idx}`}>
                {idx === ledgerSelectionIndex ? theme.inverse(row) : theme.muted(row)}
              </Text>
            )
          })}
          <Text>{theme.dim('Use ↑/↓ + Enter, or type a number then Enter.')}</Text>
        </Box>
      )}

      <Box borderStyle="single" borderColor={theme.panel} marginTop={1} paddingX={1}>
        <Text>{busy ? theme.dim('(busy) ') : theme.primary('vestry> ')}</Text>
        {commandPrefix ? <Text>{theme.muted(commandPrefix)}</Text> : null}
        <TextInput
          value={input}
          onChange={setInput}
          onSubmit={(value) => {
            if (busy) return
            const trimmed = value.trim()

            if (slashMenuVisible && commandPrefix.length === 0) {
              const token = trimmed.split(/\s+/)[0] ?? ''
              const hasArgs = trimmed.split(/\s+/).length > 1
              const exact = SLASH_COMMANDS.find((item) => item.command === token)
              if (!hasArgs && (token === '/' || exact)) {
                const selected = exact ?? slashMenu[slashSelection] ?? slashMenu[0]
                if (selected) {
                  applySlashSelection(selected)
                  return
                }
              }
            }

            const baseCommand = commandPrefix.trim()
            if (commandPrefix && trimmed.length === 0) {
              if (baseCommand === '/help' || baseCommand === '/query' || baseCommand === '/exit') {
                setInput('')
                setCommandPrefix('')
                void runCommand(baseCommand)
              }
              return
            }

            setInput('')
            const merged = `${commandPrefix}${trimmed}`.trim()
            setCommandPrefix('')

            if (!merged) return

            void runCommand(merged)
          }}
        />
      </Box>

      {slashMenuVisible && (
        <Box
          borderStyle="single"
          borderColor={theme.panel}
          flexDirection="column"
          marginLeft={8}
          paddingX={1}
        >
          {slashMenu.map((item, idx) => {
            const label = `${item.command.padEnd(8)}  ${item.description}`
            return (
              <Text key={item.command}>
                {idx === slashSelection ? theme.inverse(label) : theme.muted(label)}
              </Text>
            )
          })}
        </Box>
      )}
    </Box>
  )
}
