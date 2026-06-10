import { AccountCardFace } from '@/components/accounts/AccountCardFace'
import type { AccountResponse } from '@/shared/api'
import { ScrollReveal } from './motion'
import { AppWindow, SectionTitle, SmallTile } from './primitives'

/**
 * Everything that is deliberately *not* AI — the deterministic system of
 * record — compressed into one quiet grid: the wallet (production card art),
 * the renewal calendar, the net-worth trajectory, statement cycles, and the
 * double-entry invariants underneath. One section, no theatrics.
 */

// --- Wallet marquee (production AccountCardFace art) -----------------------

interface DemoWalletCard {
  name: string
  network?: 'visa' | 'mastercard'
  caption: string
  balance: string
}

const demoAccount = (name: string, network?: 'visa' | 'mastercard'): AccountResponse =>
  ({
    name,
    // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
    card_network: network ?? null,
    // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
    credit_card: null,
  }) as unknown as AccountResponse

const WALLET_CARDS: DemoWalletCard[] = [
  { name: 'HSBC Red', network: 'mastercard', caption: 'Credit · Hong Kong', balance: '−HK$12,450' },
  { name: 'HSBC One', network: 'visa', caption: 'Current · Hong Kong', balance: 'HK$214,580' },
  {
    name: 'Chase Sapphire',
    network: 'visa',
    caption: 'Credit · United States',
    balance: '−US$1,206',
  },
  { name: 'SMBC', network: 'visa', caption: 'Current · Japan', balance: '¥482,300' },
  { name: 'Suica', caption: 'Transit · Japan', balance: '¥3,840' },
  {
    name: 'Standard Chartered',
    network: 'visa',
    caption: 'Savings · Hong Kong',
    balance: 'HK$96,000',
  },
  { name: 'Alipay', caption: 'Wallet · Mainland', balance: 'CN¥1,872' },
  { name: 'Rakuten Card', network: 'visa', caption: 'Credit · Japan', balance: '−¥38,500' },
  { name: 'Octopus', caption: 'Transit · Hong Kong', balance: 'HK$214' },
  { name: 'WeChat Pay', caption: 'Wallet · Mainland', balance: 'CN¥640' },
]

function WalletCard({ card }: { card: DemoWalletCard }) {
  return (
    <div className="w-[220px] md:w-[248px] shrink-0">
      <AccountCardFace account={demoAccount(card.name, card.network)} />
      <div className="mt-3.5 flex items-baseline justify-between gap-2 px-1">
        <div className="min-w-0">
          <div className="text-[12px] font-medium tracking-tight text-zinc-900 truncate">
            {card.name}
          </div>
          <div className="text-[11px] text-zinc-400 tracking-tight">{card.caption}</div>
        </div>
        <div className="text-[12px] text-zinc-700 tabular-nums tracking-tight shrink-0">
          {card.balance}
        </div>
      </div>
    </div>
  )
}

function CardMarquee() {
  return (
    <div className="marquee-mask overflow-hidden">
      <div className="marquee-track flex w-max gap-5 py-1">
        {[...WALLET_CARDS, ...WALLET_CARDS].map((card, i) => (
          <WalletCard key={`${card.name}-${i}`} card={card} />
        ))}
      </div>
    </div>
  )
}

// --- Renewal calendar (compact) ---------------------------------------------

const RENEWALS: Record<number, { name: string; amount: string }> = {
  3: { name: 'iCloud+', amount: 'HK$23' },
  12: { name: 'Spotify', amount: 'HK$58' },
  15: { name: 'Netflix', amount: 'HK$78' },
  21: { name: 'Adobe CC', amount: 'HK$188' },
  28: { name: 'Pure Fitness', amount: 'HK$480' },
}
const TODAY = 10
const WEEKDAYS = ['M', 'T', 'W', 'T', 'F', 'S', 'S']

function CalendarVignette() {
  return (
    <AppWindow>
      <div className="flex items-baseline justify-between gap-3 mb-3">
        <span className="text-[12px] font-medium tracking-tight text-zinc-900">June 2026</span>
        <span className="text-[11px] text-zinc-400 tabular-nums tracking-tight">
          5 renewals · HK$827
        </span>
      </div>
      <div className="grid grid-cols-7 gap-[3px]">
        {WEEKDAYS.map((d, i) => (
          <div
            key={`wd-${
              // biome-ignore lint/suspicious/noArrayIndexKey: weekday letters repeat.
              i
            }`}
            className="text-center text-[9px] text-zinc-400 tracking-tight pb-1"
          >
            {d}
          </div>
        ))}
        {Array.from({ length: 30 }, (_, i) => {
          const day = i + 1
          const renewal = RENEWALS[day]
          const isToday = day === TODAY
          return (
            <div
              key={day}
              className={`relative aspect-square rounded flex items-center justify-center ${
                renewal ? 'bg-zinc-50 ring-1 ring-zinc-200/80' : ''
              } ${isToday ? 'bg-zinc-900' : ''}`}
            >
              <span
                className={`text-[10px] tabular-nums tracking-tight ${
                  isToday ? 'text-white font-medium' : renewal ? 'text-zinc-900' : 'text-zinc-400'
                }`}
              >
                {day}
              </span>
              {renewal ? (
                <span className="absolute bottom-[2px] w-[3px] h-[3px] rounded-full bg-zinc-900/70" />
              ) : null}
            </div>
          )
        })}
      </div>
      <div className="mt-3 pt-2.5 border-t border-zinc-100 flex items-baseline gap-3">
        <span className="text-[11px] text-zinc-400 tabular-nums tracking-tight">Jun 15</span>
        <span className="text-[11px] text-zinc-700 tracking-tight">Netflix</span>
        <span className="ml-auto text-[11px] text-zinc-900 tabular-nums tracking-tight">HK$78</span>
      </div>
    </AppWindow>
  )
}

// --- Net-worth trajectory (compact) ------------------------------------------

function TrajectoryVignette() {
  return (
    <AppWindow>
      <div className="flex items-baseline justify-between gap-3 mb-1">
        <div>
          <div className="text-[11px] text-zinc-400 tracking-tight">Net worth · 12 months</div>
          <div className="mt-0.5 text-[18px] font-medium text-zinc-900 tabular-nums tracking-[-0.02em]">
            HK$386,200
          </div>
        </div>
        <div className="text-[12px] text-emerald-700 tabular-nums tracking-tight">+HK$88,400</div>
      </div>
      <svg
        viewBox="0 0 280 110"
        className="w-full h-auto"
        role="img"
        aria-label="Net worth trend from monthly ledger snapshots"
      >
        {[28, 56, 84].map((y) => (
          <line key={y} x1="6" y1={y} x2="274" y2={y} stroke="#f4f4f5" strokeWidth="1" />
        ))}
        <path
          d="M 6 88 L 30 85 L 55 81 L 80 83 L 104 76 L 128 69 L 153 65 L 177 58 L 202 60 L 226 53 L 250 49 L 274 45 L 274 100 L 6 100 Z"
          fill="#18181b"
          opacity="0.045"
        />
        <path
          d="M 6 88 L 30 85 L 55 81 L 80 83 L 104 76 L 128 69 L 153 65 L 177 58 L 202 60 L 226 53 L 250 49 L 274 45"
          fill="none"
          stroke="#18181b"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="274" cy="45" r="3" fill="#18181b" />
      </svg>
      <div className="mt-1.5 pt-2.5 border-t border-zinc-100">
        <span className="text-[11px] text-zinc-500 tracking-tight">
          Snapshotted monthly from the ledger — not estimated
        </span>
      </div>
    </AppWindow>
  )
}

// --- Statement cycle ---------------------------------------------------------

function StatementVignette() {
  return (
    <AppWindow>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-[12px] font-medium tracking-tight text-zinc-900">
          HSBC Red · June statement
        </span>
        <span className="text-[11px] text-zinc-400 tracking-tight">cut on the 18th</span>
      </div>
      <div className="mt-3.5 space-y-2.5">
        {[
          { label: 'Posted this cycle', value: 'HK$9,830' },
          { label: 'Pending', value: 'HK$2,620' },
          { label: 'Instalment portion due', value: 'HK$916' },
        ].map((r) => (
          <div key={r.label} className="flex items-baseline gap-3">
            <span className="text-[12px] text-zinc-500 tracking-tight">{r.label}</span>
            <span className="ml-auto text-[12px] text-zinc-900 tabular-nums tracking-tight">
              {r.value}
            </span>
          </div>
        ))}
      </div>
      <div className="mt-3.5 pt-3 border-t border-zinc-100 flex items-baseline gap-3">
        <span className="text-[12px] font-medium text-zinc-900 tracking-tight">
          Due July 9 · HK$13,366
        </span>
        <span className="ml-auto text-[11px] text-zinc-500 tracking-tight">one exact answer</span>
      </div>
    </AppWindow>
  )
}

// --- The section --------------------------------------------------------------

const LEDGER_POINTS = [
  {
    title: '178 currencies, one book.',
    body: 'Every entry is recorded in its native currency with the executed FX rate, then rolled up into one reporting position. No silent conversions.',
  },
  {
    title: 'Balances that must agree.',
    body: 'Each transaction posts to two accounts and the books must balance. If a number is off, the system knows — before you do.',
  },
  {
    title: 'In by sentence or by statement.',
    body: 'Type a line in chat, or import a CSV statement — entries take seconds either way, and land in the same audited ledger.',
  },
]

export function LedgerSection() {
  return (
    <section id="ledger" className="bg-white py-20 md:py-28 overflow-hidden">
      <div className="px-6 md:px-12">
        <div className="max-w-[1200px] mx-auto">
          <SectionTitle
            title="Underneath it all: a real ledger."
            sub="The part that is deliberately not AI. Banks, cards and wallets across borders reconciled into one double-entry book — the deterministic ground every answer above stands on."
          />
        </div>
      </div>

      <ScrollReveal delay={0.08} className="mt-12">
        <CardMarquee />
      </ScrollReveal>

      <div className="px-6 md:px-12 mt-12">
        <div className="max-w-[1200px] mx-auto">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
            <SmallTile
              title="The quiet leak, on a calendar."
              body="Every standing commitment on its real billing anchor — HK$1,180 a month all-in, HK$14,160 a year, repricing flagged the day it happens."
            >
              <CalendarVignette />
            </SmallTile>
            <SmallTile
              delay={0.06}
              title="Your trajectory, not just your balance."
              body="Net worth snapshotted monthly from the books — the same engine behind the in-app Quant page."
            >
              <TrajectoryVignette />
            </SmallTile>
            <SmallTile
              delay={0.12}
              title="Credit cards as statements, not blurs."
              body="Each card carries its real cycle — cut date, due date, posted versus pending — so “what do I owe?” has one exact answer."
            >
              <StatementVignette />
            </SmallTile>
          </div>

          <div className="mt-12 grid grid-cols-1 md:grid-cols-3 gap-10 md:gap-12">
            {LEDGER_POINTS.map((p, i) => (
              <ScrollReveal key={p.title} delay={0.06 * i}>
                <div className="rule-top pt-6">
                  <h3 className="text-[15px] font-medium tracking-tight text-zinc-900 mb-2">
                    {p.title}
                  </h3>
                  <p className="text-[13px] text-zinc-600 leading-[1.65] tracking-[-0.005em]">
                    {p.body}
                  </p>
                </div>
              </ScrollReveal>
            ))}
          </div>
        </div>
      </div>
    </section>
  )
}
