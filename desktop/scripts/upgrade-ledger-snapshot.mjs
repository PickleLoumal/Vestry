// Compare the published account contract across the 0.5.0 schema migration.
// Preserve every field except the retired account_role, and translate the old
// liquidity classification exactly as migration 20261022_0131 does.
export function upgradeLedgerSnapshot(snapshot) {
  return {
    ...snapshot,
    data: snapshot.data.map(account => {
      if (!Object.hasOwn(account, 'liquidity_class')) return account
      const { liquidity_class, account_role, ...current } = account
      return {
        ...current,
        is_liquid: account.type === 'asset' && (
          liquidity_class === null || ['cash', 'marketable', 'unclassified'].includes(liquidity_class)
        ),
      }
    }),
  }
}
