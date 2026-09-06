import type { Meta, StoryObj } from '@storybook/react-vite'
import { useState } from 'react'
import { VestrySelectionMenuShell } from '../ui/vestry-selection-menu'
import { AccountNetworkMark } from './AccountNetworkMark'
import { AccountVestrySelectionOption } from './AccountVestrySelectionOption'
import { VestryAccountPill, type VestryAccountPillSize } from './VestryAccountPill'
import type { CardNetwork } from './cardNetwork'

const NETWORKS: CardNetwork[] = ['visa', 'mastercard', 'amex', 'unionpay', 'jcb', 'generic']
const SIZES: VestryAccountPillSize[] = ['xs', 'sm', 'inline']
const accounts = NETWORKS.map((network) => ({
  id: network,
  name: network === 'generic' ? 'Cash account' : `${network} account`,
  card_network: network,
  card_last4: '3197',
}))

// The audit renders the shipped owner, with no per-brand optical corrections,
// blur, old wordmark profiles or alternative pill implementations.
function AccountPillExamples() {
  const [selectedId, setSelectedId] = useState('visa')
  return (
    <main className="space-y-8 p-8">
      <h1 className="text-xl font-medium">Account identity</h1>
      {SIZES.map((size) => (
        <section key={size} className="space-y-4">
          <h2 className="text-sm text-zinc-500">{size}</h2>
          <div className="flex flex-wrap items-center gap-4">
            {accounts.map((account) => (
              <VestryAccountPill
                key={account.id}
                variant="account"
                size={size}
                value={account.name}
                network={account.card_network}
                cardLast4={account.card_last4}
              />
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-4">
            {accounts.map((account) => (
              <VestryAccountPill
                key={account.id}
                size={size}
                value={account.name}
                network={account.card_network}
                cardLast4={account.card_last4}
              />
            ))}
          </div>
        </section>
      ))}
      <section className="space-y-4">
        <h2 className="text-sm text-zinc-500">Account selection</h2>
        <VestrySelectionMenuShell className="w-[280px] px-3 pb-1 pt-1">
          {accounts.map((account) => (
            <AccountVestrySelectionOption
              key={account.id}
              account={account}
              selected={selectedId === account.id}
              className="mx-0 w-full"
              onSelect={() => setSelectedId(account.id)}
            />
          ))}
        </VestrySelectionMenuShell>
      </section>
    </main>
  )
}

const meta = {
  title: 'Design System/Card Logos/Audit',
  component: AccountNetworkMark,
  parameters: { layout: 'centered' },
  args: { account: { card_network: 'unionpay' }, iconSize: 36 },
} satisfies Meta<typeof AccountNetworkMark>

export default meta
type Story = StoryObj<typeof meta>
export const Playground: Story = {}
export const ComponentGeometry: Story = {
  render: () => (
    <div className="flex items-center gap-6">
      {NETWORKS.map((network) => (
        <AccountNetworkMark key={network} account={{ card_network: network }} iconSize={36} />
      ))}
    </div>
  ),
}
export const UsageContexts: Story = {
  parameters: { layout: 'fullscreen' },
  render: () => <AccountPillExamples />,
}
