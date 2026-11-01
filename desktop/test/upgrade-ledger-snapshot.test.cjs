const { test } = require('node:test')
const assert = require('node:assert/strict')

const legacy = {
  count: 1,
  data: [{ id: 'canary', name: 'Upgrade canary', type: 'asset', currency_code: 'HKD',
    current_balance: 234.56, liquidity_class: 'unclassified', account_role: null,
    include_net_worth: true }],
}

test('published liquidity migration preserves the complete account snapshot', async () => {
  const { upgradeLedgerSnapshot } = await import('../scripts/upgrade-ledger-snapshot.mjs')
  for (const type of ['asset', 'liability', 'credit_card']) {
    for (const liquidity_class of [null, 'cash', 'marketable', 'unclassified', 'restricted', 'illiquid']) {
      const before = { count: 1, data: [{ ...legacy.data[0], type, liquidity_class }] }
      const { liquidity_class: removed, account_role: retired, ...fields } = before.data[0]
      const after = { count: 1, data: [{ ...fields,
        is_liquid: type === 'asset' && !['restricted', 'illiquid'].includes(liquidity_class) }] }
      assert.deepStrictEqual(upgradeLedgerSnapshot(before), upgradeLedgerSnapshot(after))
    }
  }
  assert.equal(legacy.data[0].liquidity_class, 'unclassified')
})

test('account loss, money changes and incorrect liquidity migration still fail comparison', async () => {
  const { upgradeLedgerSnapshot } = await import('../scripts/upgrade-ledger-snapshot.mjs')
  const expected = upgradeLedgerSnapshot(legacy)
  assert.throws(() => assert.deepStrictEqual(legacy, expected))
  for (const patch of [{ current_balance: 0 }, { currency_code: 'USD' }, { id: 'different' },
    { name: 'changed' }, { include_net_worth: false }, { is_liquid: false }]) {
    const changed = { count: 1, data: [{ ...expected.data[0], ...patch }] }
    assert.throws(() => assert.deepStrictEqual(upgradeLedgerSnapshot(changed), expected))
  }
  assert.throws(() => assert.deepStrictEqual(upgradeLedgerSnapshot({ count: 0, data: [] }), expected))
  const { current_balance, ...missing } = expected.data[0]
  assert.throws(() => assert.deepStrictEqual(upgradeLedgerSnapshot({ count: 1, data: [missing] }), expected))
})
