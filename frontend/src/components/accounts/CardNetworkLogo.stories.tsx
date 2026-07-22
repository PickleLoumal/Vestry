import amexLogoUrl from '@/assets/cards/amex-logo.svg'
import jcbLogoUrl from '@/assets/cards/jcb-emblem-color.png'
import mastercardLogoUrl from '@/assets/cards/mastercard-symbol.svg'
import unionPayLogoUrl from '@/assets/cards/unionpay-logo.svg'
import unionPayMonochromeLogoUrl from '@/assets/cards/unionpay-monochrome-logo.png'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { Cancel01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { Meta, StoryObj } from '@storybook/react-vite'
import { type CSSProperties, type ReactNode, useId, useState } from 'react'

import { VestrySelectionMenuShell } from '../ui/vestry-selection-menu'
import { EVIDENCE_DETAIL_PILL_CLASS } from '../widgets/evidenceDetailStyles'
import { AccountAssignmentPicker } from './AccountAssignmentPicker'
import { AccountCardPill, formatMaskedCardLast4 } from './AccountCardPill'
import { AccountFilledIdentityPill } from './AccountFilledIdentityPill'
import { AccountNetworkMark } from './AccountNetworkMark'
import { AccountVestrySelectionOption } from './AccountVestrySelectionOption'
import { CardNetworkLogo, getCardNetworkLogoGeometry } from './CardNetworkLogo'
import {
  VestryAccountPill,
  type VestryAccountPillSize,
  type VestryAccountPillVariant,
} from './VestryAccountPill'
import type { CardNetwork } from './cardNetwork'

const issuerLogoModules = import.meta.glob('../../assets/cards/issuers/*.svg', {
  eager: true,
  query: '?url',
  import: 'default',
}) as Record<string, string>

const NETWORKS: CardNetwork[] = ['visa', 'mastercard', 'amex', 'unionpay', 'jcb']

const NETWORK_LABELS: Record<CardNetwork, string> = {
  visa: 'Visa',
  mastercard: 'Mastercard',
  amex: 'American Express',
  unionpay: 'UnionPay',
  jcb: 'JCB',
  generic: 'Generic',
}

function networkAccount(
  id: string,
  name: string,
  last4: string,
  network: Exclude<CardNetwork, 'generic'>
) {
  return {
    id,
    name,
    // biome-ignore lint/style/useNamingConvention: mirrors the account API contract used by production components.
    card_last4: last4,
    // biome-ignore lint/style/useNamingConvention: mirrors the account API contract used by production components.
    card_network: network,
  }
}

const NETWORK_ACCOUNTS = [
  networkAccount('visa', 'HSBC Signature', '1048', 'visa'),
  networkAccount('mastercard', 'Citi PremierMiles', '4821', 'mastercard'),
  networkAccount('amex', 'AMEX Explorer', '3423', 'amex'),
  networkAccount('unionpay', 'HSBC Pluse', '7705', 'unionpay'),
  networkAccount('jcb', 'Platinum Corporate', '8891', 'jcb'),
]

type CanonicalAccountPillPreset = {
  label: string
  consumer?: 'canonical'
  size: VestryAccountPillSize
  variant?: VestryAccountPillVariant
  shell?: 'quick-suggestion' | 'chat-mention' | 'landing-mention'
  passValue: boolean
  passAccountName: boolean
  passCardLast4: boolean
  className?: string
  logoClassName?: string
  textClassName?: string
  interactive?: boolean
  fallbackToText?: boolean
}

type AppliedAccountPillPreset =
  | CanonicalAccountPillPreset
  | {
      label: string
      consumer: 'assignment-picker' | 'transaction-activity' | 'transaction-evidence-l2'
    }

const APPLIED_ACCOUNT_PILL_PRESETS: AppliedAccountPillPreset[] = [
  {
    label: 'Transaction / subscription table',
    size: 'xs',
    variant: 'account',
    passValue: true,
    passAccountName: true,
    passCardLast4: true,
    className: 'max-w-[11rem] border-transparent bg-zinc-50/80',
    textClassName: 'max-w-[7rem]',
  },
  {
    label: 'Subscription calendar / Quant upcoming',
    size: 'xs',
    variant: 'account',
    passValue: true,
    passAccountName: true,
    passCardLast4: true,
    className: 'max-w-[7.5rem] border-transparent bg-zinc-50/80',
    textClassName: 'max-w-[5.5rem]',
  },
  {
    label: 'CSV review',
    size: 'xs',
    variant: 'account',
    passValue: true,
    passAccountName: true,
    passCardLast4: true,
    className: 'max-w-full',
    textClassName: 'max-w-[10rem] text-zinc-700',
  },
  {
    label: 'Quick suggestion',
    size: 'sm',
    variant: 'account',
    passValue: false,
    passAccountName: true,
    passCardLast4: true,
    shell: 'quick-suggestion',
    className: 'max-w-[15rem] border-0 bg-transparent p-0',
    textClassName: 'max-w-[9rem]',
  },
  {
    label: 'Goal permission',
    size: 'sm',
    variant: 'account',
    passValue: false,
    passAccountName: true,
    passCardLast4: true,
    className: 'max-w-full font-normal',
  },
  {
    label: 'Subscription permission',
    size: 'sm',
    variant: 'account',
    passValue: true,
    passAccountName: true,
    passCardLast4: true,
  },
  {
    label: 'Transaction permission',
    size: 'xs',
    passValue: true,
    passAccountName: false,
    passCardLast4: false,
  },
  {
    label: 'Installment permission',
    size: 'sm',
    passValue: true,
    passAccountName: false,
    passCardLast4: false,
  },
  {
    label: 'Balance reconciliation',
    size: 'inline',
    variant: 'account',
    passValue: false,
    passAccountName: true,
    passCardLast4: true,
    className: 'h-[26px] max-w-[18rem]',
  },
  {
    label: 'Chat mention',
    size: 'inline',
    variant: 'account',
    passValue: true,
    passAccountName: true,
    passCardLast4: true,
    textClassName: 'max-w-[16rem]',
    interactive: true,
    fallbackToText: false,
    shell: 'chat-mention',
  },
  {
    label: 'Landing match field',
    size: 'sm',
    passValue: true,
    passAccountName: false,
    passCardLast4: false,
    className: 'gap-1 px-1.5 py-px text-[11px]',
    logoClassName: 'h-3',
  },
  {
    label: 'Landing transaction row',
    size: 'xs',
    passValue: true,
    passAccountName: false,
    passCardLast4: false,
    className: 'border-0 bg-zinc-50 text-zinc-500',
    logoClassName: 'h-2',
  },
  {
    label: 'Landing mention',
    size: 'sm',
    variant: 'account',
    passValue: true,
    passAccountName: true,
    passCardLast4: true,
    className: 'border-0 bg-zinc-100 py-[5px] pl-1.5 pr-2 text-[0.92em] leading-none',
    fallbackToText: false,
    shell: 'landing-mention',
  },
  {
    label: 'Account form / CSV queue / detail sidebar',
    consumer: 'assignment-picker',
  },
  {
    label: 'Transaction activity table',
    consumer: 'transaction-activity',
  },
  {
    label: 'Chat evidence L2',
    consumer: 'transaction-evidence-l2',
  },
]

const PILL_SCALE_FROM_SM: Record<VestryAccountPillSize, number> = {
  xs: 10 / 12,
  sm: 1,
  inline: 13 / 12,
}

const SM_PILL_METRICS = {
  fontSize: 12,
  lineHeight: 16,
  fontWeight: 500,
  gap: 4.5,
  paddingBlock: 2,
  paddingInlineStart: 7,
  paddingInlineEnd: 8,
  logoPaintedHeight: 9.5,
} as const

const STORYBOOK_PILL_INNER_BLEED_CLASS =
  "storybook-optical-pill relative isolate overflow-hidden before:pointer-events-none before:absolute before:inset-[3.5px] before:rounded-[inherit] before:bg-red-400/15 before:content-[''] [&>*]:relative [&>*]:z-[1] [&_[data-card-network-frame]]:overflow-visible [&_[data-card-network=visa]]:scale-[0.96] [&_[data-card-network=jcb]]:scale-[1.06]"

const STORYBOOK_LOGO_BLUR_CLASS: Record<VestryAccountPillSize, string> = {
  xs: '[&_[data-card-network]]:blur-[2.708px]',
  sm: '[&_[data-card-network]]:blur-[3.25px]',
  inline: '[&_[data-card-network]]:blur-[3.521px]',
}

const STORYBOOK_TEXT_BLUR_CLASS: Record<VestryAccountPillSize, string> = {
  xs: '[&>span.min-w-0]:blur-[2.708px] [&>span.text-zinc-400]:blur-[2.708px]',
  sm: '[&>span.min-w-0]:blur-[3.25px] [&>span.text-zinc-400]:blur-[3.25px]',
  inline: '[&>span.min-w-0]:blur-[3.521px] [&>span.text-zinc-400]:blur-[3.521px]',
}

const STORYBOOK_LAST4_GAP_CLASS: Record<VestryAccountPillSize, string> = {
  xs: '[&>span.text-zinc-400]:ml-[0.417px]',
  sm: '[&>span.text-zinc-400]:ml-[0.5px]',
  inline: '[&>span.text-zinc-400]:ml-[0.542px]',
}

const STORYBOOK_VISA_OPTICAL_OFFSET_CLASS: Record<VestryAccountPillSize, string> = {
  xs: '[&_[data-card-network=visa]]:translate-x-[-1.667px]',
  sm: '[&_[data-card-network=visa]]:translate-x-[-2px]',
  inline: '[&_[data-card-network=visa]]:translate-x-[-2.167px]',
}

const STORYBOOK_VISA_TEXT_GAP_CLASS: Record<VestryAccountPillSize, string> = {
  xs: '[&>[data-card-network-frame=visa]]:mr-[-2.083px] [&>img[data-card-network=visa]]:mr-[-2.083px]',
  sm: '[&>[data-card-network-frame=visa]]:mr-[-2.5px] [&>img[data-card-network=visa]]:mr-[-2.5px]',
  inline:
    '[&>[data-card-network-frame=visa]]:mr-[-2.708px] [&>img[data-card-network=visa]]:mr-[-2.708px]',
}

const STORYBOOK_JCB_TEXT_GAP_CLASS: Record<VestryAccountPillSize, string> = {
  xs: '[&_[data-card-network=jcb]]:mr-[0.833px]',
  sm: '[&_[data-card-network=jcb]]:mr-[1px]',
  inline: '[&_[data-card-network=jcb]]:mr-[1.083px]',
}

const STORYBOOK_JCB_UNIONPAY_LEFT_GAP_CLASS: Record<VestryAccountPillSize, string> = {
  xs: '[&>[data-card-network-frame=jcb]]:ml-[0.833px] [&>[data-card-network-frame=unionpay]]:ml-[0.833px] [&>img[data-card-network=jcb]]:ml-[0.833px] [&>img[data-card-network=unionpay]]:ml-[0.833px]',
  sm: '[&>[data-card-network-frame=jcb]]:ml-[1px] [&>[data-card-network-frame=unionpay]]:ml-[1px] [&>img[data-card-network=jcb]]:ml-[1px] [&>img[data-card-network=unionpay]]:ml-[1px]',
  inline:
    '[&>[data-card-network-frame=jcb]]:ml-[1.083px] [&>[data-card-network-frame=unionpay]]:ml-[1.083px] [&>img[data-card-network=jcb]]:ml-[1.083px] [&>img[data-card-network=unionpay]]:ml-[1.083px]',
}

const STORYBOOK_AMEX_LEFT_GAP_CLASS: Record<VestryAccountPillSize, string> = {
  xs: '[&>[data-card-network-frame=amex]]:ml-[0.833px] [&>img[data-card-network=amex]]:ml-[0.833px]',
  sm: '[&>[data-card-network-frame=amex]]:ml-[1px] [&>img[data-card-network=amex]]:ml-[1px]',
  inline:
    '[&>[data-card-network-frame=amex]]:ml-[1.083px] [&>img[data-card-network=amex]]:ml-[1.083px]',
}

function withStorybookPillInnerBleed(
  className?: string,
  size: VestryAccountPillSize = 'sm'
): string {
  return [
    STORYBOOK_PILL_INNER_BLEED_CLASS,
    STORYBOOK_LOGO_BLUR_CLASS[size],
    STORYBOOK_TEXT_BLUR_CLASS[size],
    STORYBOOK_LAST4_GAP_CLASS[size],
    STORYBOOK_VISA_OPTICAL_OFFSET_CLASS[size],
    STORYBOOK_VISA_TEXT_GAP_CLASS[size],
    STORYBOOK_JCB_TEXT_GAP_CLASS[size],
    STORYBOOK_JCB_UNIONPAY_LEFT_GAP_CLASS[size],
    STORYBOOK_AMEX_LEFT_GAP_CLASS[size],
    className,
  ]
    .filter(Boolean)
    .join(' ')
}

function proportionalPillStyle(
  size: VestryAccountPillSize,
  {
    selection = false,
    compactTrailing = false,
  }: { selection?: boolean; compactTrailing?: boolean } = {}
): CSSProperties {
  const scale = PILL_SCALE_FROM_SM[size]
  const selectionEndPadding = SM_PILL_METRICS.paddingInlineStart - 2
  const compactTrailingEndPadding = SM_PILL_METRICS.paddingInlineStart - 4

  return {
    height: 'auto',
    fontSize: SM_PILL_METRICS.fontSize * scale,
    lineHeight: `${SM_PILL_METRICS.lineHeight * scale}px`,
    fontWeight: SM_PILL_METRICS.fontWeight,
    gap: SM_PILL_METRICS.gap * scale,
    paddingBlock: SM_PILL_METRICS.paddingBlock * scale,
    paddingInlineStart: SM_PILL_METRICS.paddingInlineStart * scale,
    paddingInlineEnd:
      (compactTrailing
        ? compactTrailingEndPadding
        : selection
          ? selectionEndPadding
          : SM_PILL_METRICS.paddingInlineEnd) * scale,
  }
}

const RAW_NETWORK_ASSETS = [
  {
    name: 'American Express',
    file: 'amex-logo.svg',
    src: amexLogoUrl,
    network: 'amex',
  },
  {
    name: 'Visa',
    file: 'visa-logo.svg',
    src: visaLogoUrl,
    network: 'visa',
  },
  {
    name: 'Mastercard',
    file: 'mastercard-symbol.svg',
    src: mastercardLogoUrl,
    network: 'mastercard',
  },
  {
    name: 'UnionPay',
    file: 'unionpay-logo.svg',
    src: unionPayLogoUrl,
    network: 'unionpay',
  },
  {
    name: 'UnionPay monochrome',
    file: 'unionpay-monochrome-logo.png',
    src: unionPayMonochromeLogoUrl,
    network: 'unionpay',
    tone: 'silver',
  },
  {
    name: 'JCB',
    file: 'jcb-emblem-color.png',
    src: jcbLogoUrl,
    network: 'jcb',
  },
] satisfies Array<{
  name: string
  file: string
  src: string
  network: Exclude<CardNetwork, 'generic'>
  tone?: 'brand' | 'silver'
}>

const ISSUER_ASSETS = Object.entries(issuerLogoModules)
  .map(([path, src]) => ({
    name:
      path
        .split('/')
        .pop()
        ?.replace(/\.svg$/, '') ?? path,
    file: path.split('/').pop() ?? path,
    src,
  }))
  .sort((a, b) => a.name.localeCompare(b.name))

type LegacyProfile = {
  label: string
  source: string
  surface?: 'light' | 'dark'
  logoClassName: (network: CardNetwork) => string
}

const LEGACY_PROFILES: LegacyProfile[] = [
  {
    label: 'Account form dropdown',
    source: 'AccountsPage · CardBrandMark',
    logoClassName: (network) => {
      if (network === 'amex' || network === 'jcb') return 'h-4 w-auto'
      if (network === 'visa') return 'h-3 w-auto'
      return 'h-3.5 w-auto'
    },
  },
  {
    label: 'CSV network control',
    source: 'CsvImportAccountsConfirm',
    logoClassName: (network) => {
      if (network === 'visa') return 'h-3 w-auto'
      if (network === 'amex' || network === 'jcb') return 'h-5 w-auto'
      return 'h-4 w-auto'
    },
  },
  {
    label: 'Installment permission',
    source: 'ToolPermissionCard/installment',
    logoClassName: (network) => {
      if (network === 'visa') return 'h-3.5 w-auto'
      if (network === 'mastercard') return 'h-5 w-auto'
      if (network === 'unionpay') return 'h-[18px] w-auto'
      return 'w-auto'
    },
  },
  {
    label: 'Quant wallet card',
    source: 'OverviewWalletCard',
    surface: 'dark',
    logoClassName: (network) =>
      network === 'visa' ? 'h-5 w-auto opacity-95' : 'h-6 w-auto opacity-95',
  },
  {
    label: 'Landing mention demo',
    source: 'LedgerSolutionSection',
    logoClassName: (network) => {
      if (network === 'mastercard') return 'h-5 w-auto'
      if (network === 'visa') return 'h-2 w-auto'
      return 'h-4 w-auto'
    },
  },
]

function AuditPage({
  children,
  opticalAudit,
}: {
  children: ReactNode
  opticalAudit?: boolean
}) {
  return (
    <main
      data-optical-audit={opticalAudit === undefined ? undefined : opticalAudit ? 'on' : 'off'}
      className="min-h-screen bg-[#f6f6f3] px-6 py-10 font-sans text-zinc-950 sm:px-10 lg:px-14"
      style={{
        backgroundImage:
          'linear-gradient(rgba(24,24,27,0.035) 1px, transparent 1px), linear-gradient(90deg, rgba(24,24,27,0.035) 1px, transparent 1px)',
        backgroundSize: '24px 24px',
      }}
    >
      {opticalAudit !== undefined ? (
        <style>{`
          [data-optical-audit='off'] .storybook-optical-pill::before {
            display: none;
          }

          [data-optical-audit='off'] .storybook-optical-pill [data-card-network] {
            filter: none;
          }

          [data-optical-audit='off'] .storybook-optical-pill > span.min-w-0,
          [data-optical-audit='off'] .storybook-optical-pill > span.text-zinc-400 {
            filter: none;
          }
        `}</style>
      ) : null}
      <div className="mx-auto max-w-[1760px]">{children}</div>
    </main>
  )
}

function AuditHeader({
  eyebrow,
  title,
}: {
  eyebrow: string
  title: string
}) {
  return (
    <header className="mb-10 max-w-4xl">
      <p className="mb-3 font-mono text-[11px] uppercase tracking-[0.18em] text-zinc-500">
        {eyebrow}
      </p>
      <h1 className="text-balance text-4xl font-medium tracking-[-0.045em] text-zinc-950 sm:text-5xl">
        {title}
      </h1>
    </header>
  )
}

function AuditSection({
  index,
  title,
  children,
}: {
  index: string
  title: string
  children: ReactNode
}) {
  return (
    <section className="border-t border-zinc-300/80 py-9">
      <div className="mb-7 grid gap-2 lg:grid-cols-[6rem_1fr] lg:items-start">
        <span className="font-mono text-[11px] tracking-[0.16em] text-zinc-400">{index}</span>
        <h2 className="text-lg font-medium tracking-[-0.025em]">{title}</h2>
      </div>
      {children}
    </section>
  )
}

const RAW_ASSET_PAINTED_HEIGHT_PX = 48

function AssetCard({
  name,
  file,
  src,
  network,
  tone = 'brand',
}: {
  name: string
  file: string
  src: string
  network?: Exclude<CardNetwork, 'generic'>
  tone?: 'brand' | 'silver'
}) {
  const geometry = network ? getCardNetworkLogoGeometry(network, tone) : null
  const sourceUnit = file.endsWith('.png') ? 'px' : 'SVG units'

  return (
    <article className="overflow-hidden rounded-2xl border border-zinc-200 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.03)]">
      <div className="flex h-28 items-center justify-center border-b border-zinc-100 bg-[linear-gradient(45deg,#fafafa_25%,transparent_25%),linear-gradient(-45deg,#fafafa_25%,transparent_25%),linear-gradient(45deg,transparent_75%,#fafafa_75%),linear-gradient(-45deg,transparent_75%,#fafafa_75%)] bg-[length:16px_16px] bg-[position:0_0,0_8px,8px_-8px,-8px_0px] p-5">
        {network ? (
          <CardNetworkLogo
            network={network}
            tone={tone}
            paintedHeight={RAW_ASSET_PAINTED_HEIGHT_PX}
          />
        ) : (
          <img src={src} alt={name} className="max-h-16 max-w-full object-contain" />
        )}
      </div>
      <div className="px-3 py-2.5">
        <p className="text-[12px] font-medium text-zinc-800">{name}</p>
        <p className="mt-0.5 truncate font-mono text-[9px] text-zinc-400">{file}</p>
        {geometry ? (
          <dl className="mt-2 space-y-1 border-t border-zinc-100 pt-2 font-mono text-[9px] leading-tight text-zinc-500">
            <div className="flex items-baseline justify-between gap-2">
              <dt>canvas</dt>
              <dd className="text-right tabular-nums text-zinc-700">
                {geometry.canvas.width} × {geometry.canvas.height} {sourceUnit}
              </dd>
            </div>
            <div className="flex items-baseline justify-between gap-2">
              <dt>paint</dt>
              <dd className="text-right tabular-nums text-zinc-700">
                {geometry.paintedBounds.width} × {geometry.paintedBounds.height} {sourceUnit}
              </dd>
            </div>
            <div className="flex items-baseline justify-between gap-2">
              <dt>origin</dt>
              <dd className="text-right tabular-nums text-zinc-700">
                x {geometry.paintedBounds.x} · y {geometry.paintedBounds.y}
              </dd>
            </div>
          </dl>
        ) : null}
      </div>
    </article>
  )
}

function NetworkColumnLabels() {
  return (
    <div className="grid grid-cols-[11rem_repeat(5,minmax(7rem,1fr))] gap-px overflow-hidden rounded-t-xl border border-b-0 border-zinc-200 bg-zinc-200">
      <div className="bg-zinc-50 px-3 py-2" />
      {NETWORKS.map((network) => (
        <div
          key={network}
          className="bg-zinc-50 px-3 py-2 text-center font-mono text-[9px] uppercase tracking-[0.08em] text-zinc-500"
        >
          {NETWORK_LABELS[network]}
        </div>
      ))}
    </div>
  )
}

function ComparisonRow({
  label,
  detail,
  dark = false,
  renderLogo,
}: {
  label: string
  detail?: string
  dark?: boolean
  renderLogo: (network: CardNetwork) => ReactNode
}) {
  return (
    <div className="grid grid-cols-[11rem_repeat(5,minmax(7rem,1fr))] gap-px border-x border-t border-zinc-200 bg-zinc-200 last:rounded-b-xl last:border-b last:[&>*:first-child]:rounded-bl-xl last:[&>*:last-child]:rounded-br-xl">
      <div className="flex min-h-20 flex-col justify-center bg-white px-3 py-3">
        <span className="text-[12px] font-medium text-zinc-800">{label}</span>
        {detail ? <span className="mt-1 font-mono text-[9px] text-zinc-400">{detail}</span> : null}
      </div>
      {NETWORKS.map((network) => (
        <div
          key={network}
          className={`flex min-h-20 items-center justify-center px-4 py-3 ${
            dark ? 'bg-zinc-900' : 'bg-white'
          }`}
        >
          {renderLogo(network)}
        </div>
      ))}
    </div>
  )
}

function RawAssetsStory() {
  return (
    <AuditPage>
      <AuditHeader
        eyebrow="Asset census / exact bounds"
        title="Every card logo currently in the repository"
      />
      <AuditSection index="01" title="Network marks">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          {RAW_NETWORK_ASSETS.map((asset) => (
            <AssetCard key={asset.file} {...asset} />
          ))}
        </div>
      </AuditSection>
      <AuditSection index="02" title="Issuer and wallet marks">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-6">
          {ISSUER_ASSETS.map((asset) => (
            <AssetCard key={asset.file} {...asset} />
          ))}
        </div>
      </AuditSection>
    </AuditPage>
  )
}

function ComponentGeometryStory() {
  return (
    <AuditPage>
      <AuditHeader
        eyebrow="Geometry baseline / current behavior"
        title="One renderer, several incompatible size contracts"
      />
      <NetworkColumnLabels />
      <ComparisonRow
        label="Component default"
        detail="No className"
        renderLogo={(network) => <CardNetworkLogo network={network} />}
      />
      <ComparisonRow
        label="Fixed 16 px box"
        detail="size-4 object-contain"
        renderLogo={(network) => (
          <CardNetworkLogo network={network} className="size-4 object-contain" />
        )}
      />
      <ComparisonRow
        label="Dark surface"
        detail="surface=dark · h-6"
        dark
        renderLogo={(network) => (
          <CardNetworkLogo network={network} surface="dark" className="h-6 w-auto" />
        )}
      />
      {LEGACY_PROFILES.map((profile) => (
        <ComparisonRow
          key={profile.label}
          label={profile.label}
          detail={profile.source}
          dark={profile.surface === 'dark'}
          renderLogo={(network) => (
            <CardNetworkLogo
              network={network}
              surface={profile.surface}
              className={profile.logoClassName(network)}
            />
          )}
        />
      ))}
    </AuditPage>
  )
}

function PillMatrix({
  size,
  selection = false,
  dashed = false,
  preselected = false,
}: {
  size: VestryAccountPillSize
  selection?: boolean
  dashed?: boolean
  preselected?: boolean
}) {
  const scale = PILL_SCALE_FROM_SM[size]
  return (
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
      {NETWORK_ACCOUNTS.map((account) => {
        const pill = (
          <VestryAccountPill
            value={account.name}
            accountName={account.name}
            cardLast4={account.card_last4}
            network={account.card_network}
            variant="account"
            size={size}
            className={withStorybookPillInnerBleed(
              dashed || preselected ? 'border-dashed text-zinc-900' : 'text-zinc-900',
              size
            )}
            style={proportionalPillStyle(size, {
              selection: selection || preselected,
              compactTrailing: preselected,
            })}
            last4ClassName="font-normal tracking-[0.025em] tabular-nums"
            logoPaintedHeight={SM_PILL_METRICS.logoPaintedHeight * PILL_SCALE_FROM_SM[size]}
            interactive={selection}
            trailing={
              selection ? (
                <HugeiconsIcon
                  icon={ArrowDown01Icon}
                  size={Math.round(10 * PILL_SCALE_FROM_SM[size])}
                  strokeWidth={1.8}
                  className="text-zinc-400"
                  aria-hidden
                />
              ) : preselected ? (
                <span className="flex items-center">
                  <button
                    type="button"
                    aria-label={`Confirm ${account.name}`}
                    title={`Confirm ${account.name}`}
                    className="grid place-items-center rounded-full text-zinc-400 transition-[background-color,color,transform] hover:bg-zinc-100 hover:text-zinc-900 active:scale-[0.96]"
                    style={{ width: 20 * scale, height: 20 * scale }}
                  >
                    <PreselectedCheckIcon size={13 * scale} />
                  </button>
                  <button
                    type="button"
                    aria-label={`Dismiss ${account.name}`}
                    title={`Dismiss ${account.name}`}
                    className="grid place-items-center rounded-full text-zinc-400 transition-[background-color,color,transform] hover:bg-zinc-100 hover:text-zinc-900 active:scale-[0.96]"
                    style={{ width: 20 * scale, height: 20 * scale }}
                  >
                    <HugeiconsIcon
                      icon={Cancel01Icon}
                      size={Math.round(11 * scale)}
                      strokeWidth={2}
                      aria-hidden
                    />
                  </button>
                </span>
              ) : undefined
            }
          />
        )

        return (
          <div key={account.id} className="flex min-h-10 items-center">
            {selection ? (
              <button
                type="button"
                className="group inline-flex rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-2"
                aria-label={`Select ${account.name}`}
              >
                {pill}
              </button>
            ) : (
              pill
            )}
          </div>
        )
      })}
    </div>
  )
}

function PreselectedCheckIcon({ size }: { size: number }) {
  const filterId = `preselected-check-${useId().replaceAll(':', '')}`

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 15 15"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      className="shrink-0"
    >
      <defs>
        <filter id={filterId} x="-10%" y="-10%" width="120%" height="120%">
          <feMorphology in="SourceGraphic" operator="erode" radius="0.18" />
        </filter>
      </defs>
      <path
        d="M11.4669 3.72684C11.7558 3.91574 11.8369 4.30308 11.648 4.59198L7.39799 11.092C7.29783 11.2452 7.13556 11.3467 6.95402 11.3699C6.77247 11.3931 6.58989 11.3355 6.45446 11.2124L3.70446 8.71241C3.44905 8.48022 3.43023 8.08494 3.66242 7.82953C3.89461 7.57412 4.28989 7.55529 4.5453 7.78749L6.75292 9.79441L10.6018 3.90792C10.7907 3.61902 11.178 3.53795 11.4669 3.72684Z"
        fill="currentColor"
        fillRule="evenodd"
        clipRule="evenodd"
        filter={`url(#${filterId})`}
      />
    </svg>
  )
}

function AppliedAccountPillPreview({
  preset,
  account,
}: {
  preset: AppliedAccountPillPreset
  account: (typeof NETWORK_ACCOUNTS)[number]
}) {
  if (preset.consumer === 'assignment-picker') {
    return (
      <AccountAssignmentPicker
        label={account.name}
        filled
        leading={<AccountNetworkMark account={account} />}
        meta={formatMaskedCardLast4(account.card_last4)}
        ariaLabel={`Change account ${account.name}`}
        accounts={NETWORK_ACCOUNTS}
        onSelect={() => undefined}
      />
    )
  }

  if (preset.consumer === 'transaction-evidence-l2') {
    return (
      <AccountFilledIdentityPill
        name={account.name}
        className={withStorybookPillInnerBleed(EVIDENCE_DETAIL_PILL_CLASS)}
      />
    )
  }

  if (preset.consumer === 'transaction-activity') {
    return (
      <AccountFilledIdentityPill
        account={account}
        name={account.name}
        className={withStorybookPillInnerBleed('[&_span.min-w-0]:max-w-[7rem]')}
      />
    )
  }

  const pill = (
    <AccountCardPill
      value={preset.passValue ? account.name : undefined}
      accountName={preset.passAccountName ? account.name : undefined}
      cardLast4={preset.passCardLast4 ? account.card_last4 : undefined}
      network={account.card_network}
      size={preset.size}
      variant={preset.variant}
      className={withStorybookPillInnerBleed(preset.className, preset.size)}
      logoClassName={preset.logoClassName}
      textClassName={preset.textClassName}
      interactive={preset.interactive}
      fallbackToText={preset.fallbackToText}
    />
  )

  if (preset.shell === 'quick-suggestion') {
    return (
      <button
        type="button"
        aria-label={`Use suggested account: ${account.name}`}
        title={`Use suggested account: ${account.name}`}
        className="relative inline-flex h-[26px] max-w-[18rem] items-center gap-1.5 rounded-full border border-dashed border-zinc-300 bg-white px-2.5 text-[12px] font-normal text-zinc-600 transition-[color,background-color,border-color,transform] duration-150 ease-out after:absolute after:-inset-y-[7px] after:inset-x-0 after:content-[''] hover:border-zinc-400 hover:bg-zinc-50/70 hover:text-zinc-900 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:opacity-50"
      >
        {pill}
      </button>
    )
  }

  if (preset.shell === 'chat-mention') {
    return (
      <button
        type="button"
        className="group inline-flex max-w-full items-center rounded-full border-0 bg-transparent p-0 align-middle leading-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-2"
        aria-label={`Account ${account.name}`}
      >
        {pill}
      </button>
    )
  }

  if (preset.shell === 'landing-mention') {
    return <span className="inline-flex align-middle">{pill}</span>
  }

  return <span className="inline-flex min-w-0">{pill}</span>
}

function AppliedAccountPillMatrix() {
  return (
    <div className="overflow-x-auto pb-1">
      <div className="min-w-max space-y-4 pl-[11rem]">
        <div className="grid grid-cols-[repeat(5,18rem)] gap-3">
          {NETWORK_ACCOUNTS.map((account) => (
            <span
              key={account.id}
              className="font-mono text-[9px] uppercase tracking-[0.08em] text-zinc-400"
            >
              {NETWORK_LABELS[account.card_network]}
            </span>
          ))}
        </div>
        {APPLIED_ACCOUNT_PILL_PRESETS.map((preset) => (
          <div
            key={preset.label}
            className="relative grid min-h-10 grid-cols-[repeat(5,18rem)] items-center gap-3"
          >
            <span className="absolute inset-y-0 right-full mr-4 flex w-[10rem] items-center text-[12px] font-normal leading-4 text-zinc-500">
              {preset.label}
            </span>
            {NETWORK_ACCOUNTS.map((account) => (
              <div key={account.id} className="flex min-w-0 items-center">
                <AppliedAccountPillPreview preset={preset} account={account} />
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  )
}

function UsageContextsStory() {
  const [opticalAudit, setOpticalAudit] = useState(true)

  return (
    <AuditPage opticalAudit={opticalAudit}>
      <button
        type="button"
        role="switch"
        aria-checked={opticalAudit}
        onClick={() => setOpticalAudit((enabled) => !enabled)}
        className="fixed right-6 top-5 z-50 inline-flex h-8 items-center gap-2 rounded-full border border-zinc-200 bg-white px-2.5 text-[11px] font-medium text-zinc-700 shadow-[0_4px_18px_rgba(24,24,27,0.08)] transition-colors hover:border-zinc-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/30 focus-visible:ring-offset-2"
      >
        <span>Blur + bleed</span>
        <span
          aria-hidden
          className={`relative h-4 w-7 rounded-full transition-colors ${
            opticalAudit ? 'bg-red-400/70' : 'bg-zinc-200'
          }`}
        >
          <span
            className={`absolute left-0 top-0.5 size-3 rounded-full bg-white shadow-sm transition-transform ${
              opticalAudit ? 'translate-x-3.5' : 'translate-x-0.5'
            }`}
          />
        </span>
      </button>
      <AuditHeader
        eyebrow="Consumer audit / live components"
        title="Logo behavior inside the actual account UI"
      />

      <AuditSection index="01" title="Account network mark">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {NETWORK_ACCOUNTS.map((account) => (
            <div key={account.id} className="flex min-h-10 items-center gap-3">
              <AccountNetworkMark account={account} />
              <span className="min-w-0 truncate text-[12px] text-zinc-700">
                {NETWORK_LABELS[account.card_network]}
              </span>
            </div>
          ))}
        </div>
      </AuditSection>

      <AuditSection index="02" title="Canonical account pills">
        <div className="space-y-5 rounded-2xl border border-zinc-200 bg-white p-5">
          {(['xs', 'sm', 'inline'] as VestryAccountPillSize[]).map((size) => (
            <div key={size}>
              <p className="mb-2 font-mono text-[9px] uppercase tracking-[0.12em] text-zinc-400">
                size / {size}
              </p>
              <PillMatrix size={size} />
            </div>
          ))}
          <div className="border-t border-zinc-100 pt-5">
            <p className="mb-2 font-mono text-[9px] uppercase tracking-[0.12em] text-zinc-400">
              variant / selection
            </p>
            <div className="space-y-5">
              {(['xs', 'sm', 'inline'] as VestryAccountPillSize[]).map((size) => (
                <div key={size}>
                  <p className="mb-2 font-mono text-[9px] uppercase tracking-[0.12em] text-zinc-400">
                    size / {size}
                  </p>
                  <PillMatrix size={size} selection />
                </div>
              ))}
            </div>
          </div>
          <div className="border-t border-zinc-100 pt-5">
            <p className="mb-2 font-mono text-[9px] uppercase tracking-[0.12em] text-zinc-400">
              variant / selection / dashed
            </p>
            <div className="space-y-5">
              {(['xs', 'sm', 'inline'] as VestryAccountPillSize[]).map((size) => (
                <div key={size}>
                  <p className="mb-2 font-mono text-[9px] uppercase tracking-[0.12em] text-zinc-400">
                    size / {size}
                  </p>
                  <PillMatrix size={size} selection dashed />
                </div>
              ))}
            </div>
          </div>
          <div className="border-t border-zinc-100 pt-5">
            <p className="mb-2 font-mono text-[9px] uppercase tracking-[0.12em] text-zinc-400">
              variant / preselected
            </p>
            <div className="space-y-5">
              {(['xs', 'sm', 'inline'] as VestryAccountPillSize[]).map((size) => (
                <div key={size}>
                  <p className="mb-2 font-mono text-[9px] uppercase tracking-[0.12em] text-zinc-400">
                    size / {size}
                  </p>
                  <PillMatrix size={size} preselected />
                </div>
              ))}
            </div>
          </div>
        </div>
      </AuditSection>

      <AuditSection index="03" title="Applied account pill variants">
        <AppliedAccountPillMatrix />
      </AuditSection>

      <AuditSection index="04" title="Account selection dropdown">
        <div>
          <VestrySelectionMenuShell className="w-[240px] px-3 pb-1 pt-1">
            {NETWORK_ACCOUNTS.map((account, index) => (
              <AccountVestrySelectionOption
                key={account.id}
                account={account}
                selected={index === 0}
                active={index === 2}
                className="mx-0 w-full"
                onSelect={() => undefined}
              />
            ))}
          </VestrySelectionMenuShell>
        </div>
      </AuditSection>

      <AuditSection index="05" title="Filled ledger identity pills">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          {NETWORK_ACCOUNTS.map((account) => (
            <div key={account.id} className="flex min-h-10 items-center">
              <AccountFilledIdentityPill account={account} />
            </div>
          ))}
        </div>
      </AuditSection>
    </AuditPage>
  )
}

const meta = {
  title: 'Design System/Card Logos/Audit',
  component: CardNetworkLogo,
  parameters: {
    layout: 'fullscreen',
  },
  args: {
    network: 'visa',
    surface: 'light',
    tone: 'brand',
  },
  argTypes: {
    network: {
      control: 'select',
      options: NETWORKS,
    },
    surface: {
      control: 'inline-radio',
      options: ['light', 'dark'],
    },
    tone: {
      control: 'inline-radio',
      options: ['brand', 'silver'],
    },
  },
} satisfies Meta<typeof CardNetworkLogo>

export default meta

type Story = StoryObj<typeof meta>

export const Playground: Story = {
  parameters: { layout: 'centered' },
  render: (args) => (
    <div
      className={`flex size-40 items-center justify-center rounded-3xl ${
        args.surface === 'dark' ? 'bg-zinc-900' : 'border border-zinc-200 bg-white'
      }`}
    >
      <CardNetworkLogo {...args} />
    </div>
  ),
}

export const RawAssetInventory: Story = {
  render: () => <RawAssetsStory />,
}

export const ComponentGeometry: Story = {
  render: () => <ComponentGeometryStory />,
}

export const UsageContexts: Story = {
  render: () => <UsageContextsStory />,
}
