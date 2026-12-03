import assert from 'node:assert/strict'
import { PassThrough } from 'node:stream'
import test from 'node:test'
import { setTimeout as wait } from 'node:timers/promises'
import { stripVTControlCharacters } from 'node:util'
import { render } from 'ink'
import { ApiClient, type RequestOptions } from '../api/client'
import { VestryInkApp } from './app'
import type { BookingDraft } from './booking'
import { reviewBooking } from './booking'

const accounts = [
  { id: 'a', name: 'Wallet', currency_code: 'HKD', type: 'asset', card_network: 'generic' },
  { id: 'b', name: 'Bank', currency_code: 'USD', type: 'asset', card_network: 'generic' },
  { id: 'c', name: 'Cash', currency_code: 'HKD', type: 'asset', card_network: 'generic' },
]
const parsed: BookingDraft['parsed'] = {
  type: 'expense',
  amount_decimal: '90071992547409.91',
  amount: 90071992547409.9,
  description: 'Payment',
  date: '2026-12-01',
  currency: 'USD',
  source_account_id: 'a',
}

test('preserves the exact parsed monetary unit and decimal', () => {
  for (const currency of ['USD', 'HKD']) {
    const result = reviewBooking({ parsed: { ...parsed, currency }, accounts })
    assert.equal(result.kind, 'confirm')
    assert.equal(result.payload.currency, currency)
    assert.equal(result.payload.amount, '90071992547409.91')
    assert.equal(result.payload.settled_amount, undefined)
  }
})

test('transfer accounts are resolved by ID independently of ordering', () => {
  for (const candidates of [accounts, [...accounts].reverse()]) {
    const transfer = { ...parsed, currency: 'HKD', type: 'transfer' as const }
    assert.equal(
      reviewBooking({ parsed: { ...transfer, source_account_id: null }, accounts: candidates })
        .kind,
      'source'
    )
    for (const id of ['a', 'removed', undefined])
      assert.equal(
        reviewBooking({ parsed: { ...transfer, destination_account_id: id }, accounts: candidates })
          .kind,
        'destination'
      )
    const complete = reviewBooking({
      parsed: { ...transfer, destination_account_id: 'c' },
      accounts: candidates,
    })
    assert.equal(complete.kind, 'confirm')
    assert.equal(complete.payload.destination_account_id, 'c')
    assert.equal(complete.payload.settled_amount, undefined)
    const received = reviewBooking({
      parsed: { ...transfer, currency: 'USD', destination_account_id: 'b' },
      accounts: candidates,
    })
    assert.equal(received.kind, 'confirm')
    assert.equal(received.payload.settled_amount, transfer.amount_decimal)
    assert.equal(received.payload.settled_currency, 'USD')
  }
})

test(
  'interactive booking confirms the chosen accounts and actual received amount once',
  { timeout: 10_000 },
  async () => {
    const submitted: unknown[] = []
    const contexts: unknown[] = []
    class Backend extends ApiClient {
      async get(path: string) {
        if (path === '/ledgers')
          return { items: [{ id: 'l', name: 'Test ledger', reporting_currency: 'HKD' }] }
        if (path === '/auth/me') return { timezone: 'Etc/UTC' }
        if (path === '/transactions/accounts/all') return { accounts }
        if (path === '/categories')
          return {
            items: [{ id: 'food', name: 'Food', full_path: 'Meals / Food', type: 'expense' }],
          }
        throw Error(path)
      }
      async post(path: string, opts?: RequestOptions) {
        if (path === '/transactions/parse') {
          contexts.push((opts?.body as { context: unknown }).context)
          return {
            ...parsed,
            type: 'transfer',
            amount_decimal: '50.00',
            currency: 'HKD',
            source_account_id: null,
          }
        }
        assert.equal(path, '/transactions')
        submitted.push(opts?.body)
        return { success: true }
      }
    }
    const stdin = Object.assign(new PassThrough(), {
      isTTY: true,
      setRawMode() {},
      ref() {},
      unref() {},
    })
    const stdout = Object.assign(new PassThrough(), { columns: 120, rows: 50 })
    let output = ''
    stdout.on('data', (chunk) => {
      output += stripVTControlCharacters(String(chunk))
    })
    const ui = render(
      <VestryInkApp
        api={new Backend({ apiUrl: 'http://example.invalid', configPath: '' })}
        initialCommand="/book transfer"
      />,
      {
        stdin: stdin as unknown as NodeJS.ReadStream,
        stdout: stdout as unknown as NodeJS.WriteStream,
        debug: true,
        exitOnCtrlC: false,
        patchConsole: false,
      }
    )
    async function expectPrompt(prompt: string) {
      for (let i = 0; i < 150 && !output.includes(prompt); i++) await wait(10)
      assert.ok(output.includes(prompt), output.slice(0, 6000))
      output = ''
    }
    async function enter(value: string) {
      stdin.write(value)
      await wait(40)
      stdin.write('\r')
    }
    try {
      await expectPrompt('Choose the source account')
      await enter('1')
      await expectPrompt('Choose the destination account')
      await enter('1')
      await expectPrompt('Enter the amount received in USD')
      await enter('6.35')
      await expectPrompt('Received: USD 6.35')
      assert.equal(submitted.length, 0)
      await enter('y')
      await expectPrompt('booked')
      assert.equal(contexts.length, 1)
      assert.deepEqual((contexts[0] as { categories: unknown }).categories, [
        { id: 'food', name: 'Food', full_path: 'Meals / Food', type: 'expense' },
      ])
      assert.deepEqual(submitted, [
        {
          type: 'transfer',
          amount: '50.00',
          currency: 'HKD',
          description: 'Payment',
          date: '2026-12-01',
          source_account_id: 'a',
          destination_account_id: 'b',
          settled_amount: '6.35',
          settled_currency: 'USD',
          category_id: null,
        },
      ])
    } finally {
      ui.unmount()
      stdin.destroy()
      stdout.destroy()
    }
  }
)
