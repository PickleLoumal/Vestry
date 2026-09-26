import amexLogo from '@/assets/cards/amex-logo.svg'
import emvChipUrl from '@/assets/cards/emv-chip.png'
import alipayLogo from '@/assets/cards/issuers/alipay.svg'
import bofaLogo from '@/assets/cards/issuers/bankofamerica.svg'
import bocLogo from '@/assets/cards/issuers/bankofchina.svg'
import capitalOneLogo from '@/assets/cards/issuers/capitalone.svg'
import chaseLogo from '@/assets/cards/issuers/chase.svg'
import citiLogo from '@/assets/cards/issuers/citi.svg'
import discoverLogo from '@/assets/cards/issuers/discover.svg'
import hsbcLogo from '@/assets/cards/issuers/hsbc.svg'
import icbcLogo from '@/assets/cards/issuers/icbc.svg'
import icocaLogo from '@/assets/cards/issuers/icoca.svg'
import mizuhoLogo from '@/assets/cards/issuers/mizuho.svg'
import mufgLogo from '@/assets/cards/issuers/mufg.svg'
import pasmoLogo from '@/assets/cards/issuers/pasmo.svg'
import rakutenLogo from '@/assets/cards/issuers/rakuten.svg'
import smbcLogo from '@/assets/cards/issuers/smbc.svg'
import standardCharteredLogo from '@/assets/cards/issuers/standardchartered.svg'
import suicaLogo from '@/assets/cards/issuers/suica.svg'
import wechatLogo from '@/assets/cards/issuers/wechat.svg'
import wellsFargoLogo from '@/assets/cards/issuers/wellsfargo.svg'
import { cn } from '@/lib/utils'
import type { AccountResponse } from '@/shared/api'
import { type CSSProperties, type ReactNode, type Ref, useState } from 'react'
import { Link } from 'react-router'
import { AccountBalancePrivacy } from './AccountBalancePrivacy'
import { AccountCardFrost } from './AccountCardFrost'
import { AccountCardNumberCharacters } from './AccountCardNumberCharacters'
import { CardNetworkLogo } from './CardNetworkLogo'
import { useAccountCardArt } from './accountCardArt'
import { ACCOUNT_CARD_COLORS, type AccountCardColor, useAccountCardColor } from './accountCardColor'
import { cardArtworkUrl, findCardArtwork } from './card-art/catalogue'
import { type CardNetwork, resolveCardNetwork } from './cardNetwork'
import './account-card-face.css'

/**
 * AccountCardFace — generative wallet-style card art. No copy on the face:
 * the card is identified by its brand color and issuer mark alone, the way
 * Apple Wallet renders provisioned cards.
 *
 * Three-tier resolution, highest available wins:
 *   1. Selected art — the user's saved design from the packaged card catalogue
 *   2. Issuer brand  — brand gradient + issuer logo as a white silhouette
 *   3. Deterministic — dark tone hashed from the account name + quiet monogram
 *
 * Issuer logos (any color) are rendered through a CSS mask, so every mark
 * lands as the same confident white silhouette regardless of source artwork.
 */

type CardKind = 'payment' | 'transit'

interface IssuerBrand {
  /** Matched (case-insensitive) against account name + credit_card.issuer. */
  aliases: string[]
  /** Dark, print-like gradient endpoints. */
  from: string
  to: string
  /** White-silhouette mark rendered via CSS mask. */
  logo?: string
  /** Logo box sizing (Tailwind classes); tune per logo aspect ratio. */
  logoSize?: string
  kind?: CardKind
}

/** Tier 2 — issuer brand registry. Colors are flattened toward dark so the white mark always reads. */
const ISSUER_BRANDS: IssuerBrand[] = [
  // ── Hong Kong ───────────────────────────────────────────────
  {
    aliases: ['hsbc', '滙豐', '汇丰', '匯豐'],
    from: '#8a1320',
    to: '#33080d',
    logo: hsbcLogo,
    logoSize: 'h-6 w-6',
  },
  { aliases: ['hang seng', 'hangseng', '恒生', '恆生'], from: '#0e6e5c', to: '#06352c' },
  {
    aliases: ['standard chartered', 'sc bank', 'scb', '渣打'],
    from: '#0f5e4f',
    to: '#0a2f43',
    logo: standardCharteredLogo,
    logoSize: 'h-7 w-7',
  },
  {
    aliases: ['bank of china', 'boc', '中银', '中國銀行', '中国银行', '中銀'],
    from: '#7d1a1d',
    to: '#330b0d',
    logo: bocLogo,
    logoSize: 'h-7 w-7',
  },
  {
    aliases: ['citibank', 'citi', '花旗'],
    from: '#1c3f6e',
    to: '#0a1a33',
    logo: citiLogo,
    logoSize: 'h-6 w-16',
  },
  { aliases: ['dbs', '星展'], from: '#7a1126', to: '#330812' },
  { aliases: ['mox'], from: '#1f1f23', to: '#0c0c0e' },
  { aliases: ['za bank', 'zabank'], from: '#2a2a30', to: '#101013' },
  {
    aliases: ['octopus', '八達通', '八达通'],
    from: '#b35309',
    to: '#5a2a06',
    kind: 'transit',
  },
  // ── United States ───────────────────────────────────────────
  {
    aliases: ['chase'],
    from: '#15497a',
    to: '#081f38',
    logo: chaseLogo,
    logoSize: 'h-6 w-6',
  },
  {
    aliases: ['american express', 'amex', '美國運通', '美国运通'],
    from: '#175a96',
    to: '#0a2742',
    logo: amexLogo,
    logoSize: 'h-7 w-7',
  },
  {
    aliases: ['bank of america', 'bofa', '美國銀行', '美国银行'],
    from: '#1a2a52',
    to: '#5c0e1d',
    logo: bofaLogo,
    logoSize: 'h-5 w-14',
  },
  {
    aliases: ['wells fargo', '富國', '富国'],
    from: '#8a1418',
    to: '#3a0a0c',
    logo: wellsFargoLogo,
    logoSize: 'h-6 w-6',
  },
  {
    aliases: ['capital one'],
    from: '#1b3a5c',
    to: '#101f33',
    logo: capitalOneLogo,
    logoSize: 'h-5 w-20',
  },
  {
    aliases: ['discover'],
    from: '#b3541e',
    to: '#4d220c',
    logo: discoverLogo,
    logoSize: 'h-5 w-20',
  },
  // ── Japan ───────────────────────────────────────────────────
  {
    aliases: ['smbc', 'sumitomo', '三井住友'],
    from: '#0e5e4f',
    to: '#06302a',
    logo: smbcLogo,
    logoSize: 'h-5 w-24',
  },
  {
    aliases: ['mufg', 'mitsubishi ufj', '三菱'],
    from: '#8a1218',
    to: '#38090c',
    logo: mufgLogo,
    logoSize: 'h-5 w-16',
  },
  {
    aliases: ['mizuho', '瑞穗', 'みずほ'],
    from: '#16386e',
    to: '#091833',
    logo: mizuhoLogo,
    logoSize: 'h-5 w-20',
  },
  {
    aliases: ['rakuten', '樂天', '乐天', '楽天'],
    from: '#7d1a1d',
    to: '#330b0d',
    logo: rakutenLogo,
    logoSize: 'h-6 w-6',
  },
  {
    aliases: ['suica'],
    from: '#1f7a4d',
    to: '#0c3a23',
    logo: suicaLogo,
    logoSize: 'h-10 w-24',
    kind: 'transit',
  },
  {
    aliases: ['pasmo'],
    from: '#a31f4f',
    to: '#470d22',
    logo: pasmoLogo,
    logoSize: 'h-8 w-24',
    kind: 'transit',
  },
  {
    aliases: ['icoca'],
    from: '#155a8a',
    to: '#082a42',
    logo: icocaLogo,
    logoSize: 'h-8 w-24',
    kind: 'transit',
  },
  // ── Mainland / wallets ──────────────────────────────────────
  {
    aliases: ['icbc', '工商银行', '工商銀行', '工行'],
    from: '#7d1a1d',
    to: '#330b0d',
    logo: icbcLogo,
    logoSize: 'h-6 w-6',
  },
  { aliases: ['cmb', '招商银行', '招商銀行', '招行'], from: '#8a1320', to: '#3d0a10' },
  {
    aliases: ['alipay', '支付宝', '支付寶'],
    from: '#155a8a',
    to: '#082a42',
    logo: alipayLogo,
    logoSize: 'h-6 w-6',
  },
  {
    aliases: ['wechat pay', '微信支付', 'weixin', '微信'],
    from: '#11633a',
    to: '#06301b',
    logo: wechatLogo,
    logoSize: 'h-6 w-6',
  },
]

const TRANSIT_NAME_HINTS = /suica|pasmo|icoca|octopus|transit|metro|mtr|八達通|八达通|交通/i

interface ResolvedCardBrand {
  tier: 'issuer' | 'fallback'
  kind: CardKind
  from: string
  to: string
  logo?: string
  logoSize?: string
  /** Fallback tier only: quiet monogram so an unknown card is never blank. */
  monogram?: string
}

function deterministicTone(name: string): { from: string; to: string } {
  let hash = 0
  for (let i = 0; i < name.length; i += 1) {
    hash = (hash * 31 + name.charCodeAt(i)) >>> 0
  }
  const hue = hash % 360
  return {
    from: `hsl(${hue} 26% 32%)`,
    to: `hsl(${hue} 32% 14%)`,
  }
}

function monogramOf(name: string): string {
  const cleaned = name.replace(/[^A-Za-z0-9\u4e00-\u9fff\s]/g, '').trim()
  if (!cleaned) return '·'
  const words = cleaned.split(/\s+/).filter(Boolean)
  if (words.length >= 2) return (words[0][0] + words[1][0]).toUpperCase()
  return cleaned.slice(0, 2).toUpperCase()
}

export function resolveCardBrand(account: {
  name: string
  // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
  credit_card?: { issuer?: string | null } | null
}): ResolvedCardBrand {
  const name = account.name ?? ''
  const issuer = account.credit_card?.issuer ?? ''
  const haystack = `${name} ${issuer}`.toLowerCase()

  const transitByName = TRANSIT_NAME_HINTS.test(haystack)

  const brand = ISSUER_BRANDS.find((entry) =>
    entry.aliases.some((alias) => haystack.includes(alias))
  )

  if (brand) {
    return {
      tier: 'issuer',
      kind: brand.kind ?? (transitByName ? 'transit' : 'payment'),
      from: brand.from,
      to: brand.to,
      logo: brand.logo,
      logoSize: brand.logoSize,
      monogram: brand.logo ? undefined : monogramOf(name),
    }
  }

  const tone = deterministicTone(name)
  return {
    tier: 'fallback',
    kind: transitByName ? 'transit' : 'payment',
    from: tone.from,
    to: tone.to,
    monogram: monogramOf(name),
  }
}

/** Any-color SVG → confident white silhouette (flatten via brightness/invert). */
function IssuerMark({
  src,
  sizeClass,
  light = false,
}: { src: string; sizeClass?: string; light?: boolean }) {
  return (
    <img
      src={src}
      alt=""
      draggable={false}
      aria-hidden
      className={cn(
        'select-none object-contain object-left brightness-0',
        light ? 'opacity-60' : 'opacity-95 invert',
        sizeClass ?? 'h-6 w-20'
      )}
    />
  )
}

function ContactlessMark({ className }: { className?: string }) {
  const cx = 0.75
  const cy = 12
  const halfDeg = 36
  const phi = (halfDeg * Math.PI) / 180
  const cos = Math.cos(phi)
  const sin = Math.sin(phi)
  const radii = [7.1, 11.3, 15.6]

  return (
    // biome-ignore lint/a11y/noSvgWithoutTitle: decorative contactless mark
    <svg className={className} viewBox="0 0 28 24" fill="none" aria-hidden>
      {radii.map((r) => {
        const x = cx + r * cos
        const yTop = cy - r * sin
        const yBot = cy + r * sin
        return (
          <path
            key={r}
            d={`M ${x} ${yTop} A ${r} ${r} 0 0 1 ${x} ${yBot}`}
            stroke="currentColor"
            strokeWidth={1.6}
            strokeLinecap="round"
          />
        )
      })}
    </svg>
  )
}

function NetworkMark({
  network,
  light = false,
  mono = false,
}: { network: CardNetwork; light?: boolean; mono?: boolean }) {
  const className =
    network === 'visa'
      ? 'h-4'
      : network === 'amex' || network === 'jcb'
        ? 'h-6'
        : network === 'unionpay'
          ? 'h-6'
          : 'h-7'
  return (
    <CardNetworkLogo
      network={network}
      surface={light ? 'light' : 'dark'}
      tone={mono ? 'mono' : 'brand'}
      className={cn('shrink-0', className)}
    />
  )
}

interface AccountCardFaceProps {
  account: AccountResponse
  className?: string
  surface?: 'brand' | 'vestry'
  detailsHref?: string
  detailsAction?: ReactNode
  onOpenDetails?: () => void
  faceRef?: Ref<HTMLDivElement>
  side?: 'front' | 'back'
  overlay?: ReactNode
  frozen?: boolean
  color?: AccountCardColor
  artId?: string | null
  animateBalance?: boolean
  /** Show only the card design, without account data or readability overlays. */
  artworkOnly?: boolean
}

function AccountCardSummary({
  account,
  className,
  detailsHref,
  detailsAction,
  onOpenDetails,
  faceRef,
  side = 'front',
  overlay,
  frozen,
  color,
  artId,
  animateBalance,
  artworkOnly = false,
}: AccountCardFaceProps) {
  const [savedColor] = useAccountCardColor(account.id)
  const artwork = findCardArtwork(artId)
  const [failedArtId, setFailedArtId] = useState<string | null>(null)
  const showArtwork = side === 'front' && artwork && failedArtId !== artwork.id
  const cardColor = color ?? savedColor
  const network = resolveCardNetwork(account.card_network, account.name)
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: Keyboard activation is owned by the native title button, not a second focusable card container.
    <div
      data-card-surface="vestry"
      data-card-artwork-only={artworkOnly || undefined}
      data-card-side={side}
      data-card-color={cardColor}
      data-card-art={showArtwork ? artwork.id : undefined}
      style={
        {
          '--card-face-color': ACCOUNT_CARD_COLORS.find((color) => color.id === cardColor)?.value,
        } as CSSProperties
      }
      ref={faceRef}
      onClick={
        onOpenDetails
          ? (event) => {
              if (!(event.target instanceof Element) || event.target.closest('button, a')) return
              onOpenDetails()
            }
          : undefined
      }
      className={cn(
        'account-card-face--vestry relative flex min-h-[220px] aspect-[1.586] flex-col justify-between gap-4 overflow-hidden p-5',
        onOpenDetails && 'cursor-pointer',
        className
      )}
    >
      {showArtwork && (
        <>
          <img
            src={cardArtworkUrl(artwork)}
            alt=""
            draggable={false}
            className="account-card-art-image"
            onError={() => setFailedArtId(artwork.id)}
          />
          {!artworkOnly && <div className="account-card-art-shade" aria-hidden />}
        </>
      )}
      {!artworkOnly && <>
      {side === 'front' ? (
        <div className="flex min-w-0 items-center justify-between gap-3">
          {detailsAction ??
            (detailsHref ? (
              <Link
                to={detailsHref}
                aria-label={`Open card ${account.name}`}
                className="account-card-face-title vestry-type-normal truncate focus-visible:outline-2 focus-visible:outline-offset-4"
              >
                {account.name}
              </Link>
            ) : (
              <span className="account-card-face-title vestry-type-normal truncate">
                {account.name}
              </span>
            ))}
          {!showArtwork && <NetworkMark network={network} mono />}
        </div>
      ) : (
        <>
          <div className="account-card-back-microprint">
            VESTRY · PERSONAL FINANCE · CARD DETAILS
          </div>
          <div className="account-card-back-stripe" aria-hidden />
          <ContactlessMark className="account-card-back-contactless size-5 opacity-40" />
        </>
      )}
      {side === 'front' ? (
        <>
          <AccountBalancePrivacy account={account} animated={animateBalance} />
          <div className="account-card-face-number vestry-type-normal tracking-wider">
            <AccountCardNumberCharacters value={`•••• •••• •••• ${account.card_last4 || '••••'}`} />
          </div>
        </>
      ) : (
        <>
          <div className="mt-auto flex items-end justify-between gap-4 vestry-type-normal opacity-65">
            <div className="min-w-0">
              <div className="vestry-type-small">Card number</div>
              <div className="mt-1 whitespace-nowrap tracking-wider">
                <AccountCardNumberCharacters
                  value={`•••• •••• •••• ${account.card_last4 || '••••'}`}
                />
              </div>
            </div>
            <div>
              <div className="vestry-type-small">Exp</div>
              <div className="mt-1 opacity-50">–</div>
            </div>
            <div>
              <div className="vestry-type-small">CVC</div>
              <div className="mt-1 opacity-50">–</div>
            </div>
          </div>
        </>
      )}
      <AccountCardFrost archived={frozen ?? !!account.archived_at} />
      {overlay}
      </>}
      {artworkOnly && !showArtwork && (
        side === 'front' ? (
          <div className="flex justify-end"><NetworkMark network={network} mono /></div>
        ) : (
          <div className="account-card-back-stripe" aria-hidden />
        )
      )}
    </div>
  )
}

export function AccountCardFace({
  account,
  className,
  surface = 'brand',
  detailsHref,
  detailsAction,
  onOpenDetails,
  faceRef,
  side,
  overlay,
  frozen,
  color,
  artId,
  animateBalance,
  artworkOnly,
}: AccountCardFaceProps) {
  const savedArtId = useAccountCardArt(account.id)
  const artwork = findCardArtwork(artId === undefined ? savedArtId : artId)
  const [failedArtId, setFailedArtId] = useState<string | null>(null)
  const artSrc = artwork && failedArtId !== artwork.id ? cardArtworkUrl(artwork) : undefined
  const brand = resolveCardBrand(account)
  const network = resolveCardNetwork(account.card_network, account.name)
  if (surface === 'vestry')
    return (
      <AccountCardSummary
        account={account}
        className={className}
        detailsHref={detailsHref}
        detailsAction={detailsAction}
        onOpenDetails={onOpenDetails}
        faceRef={faceRef}
        side={side}
        overlay={overlay}
        frozen={frozen}
        color={color}
        artId={artId === undefined ? savedArtId : artId}
        animateBalance={animateBalance}
        artworkOnly={artworkOnly}
      />
    )

  return (
    <div className={cn('relative w-full select-none', className)}>
      <div
        data-card-surface={surface}
        className={cn(
          'relative flex aspect-[1.586] w-full flex-col justify-between overflow-hidden rounded-2xl p-6',
          'text-white shadow-[0_2px_4px_rgba(0,0,0,0.18),0_18px_40px_rgba(0,0,0,0.28)] ring-1 ring-white/10'
        )}
        style={{ backgroundImage: `linear-gradient(135deg, ${brand.from}, ${brand.to})` }}
      >
        {/* Tier 1: full-bleed curated card art */}
        {artSrc ? (
          <img
            src={artSrc}
            alt=""
            draggable={false}
            className="absolute inset-0 h-full w-full object-contain"
            onError={() => setFailedArtId(artwork?.id ?? null)}
          />
        ) : (
          <>
            {/* Sheen: one diagonal light pass, no texture noise */}
            {
              <div
                aria-hidden
                className="pointer-events-none absolute inset-0 bg-gradient-to-tr from-white/[0.10] via-white/[0.02] to-transparent"
              />
            }
            {/* Radial glow anchored behind the issuer mark */}
            {
              <div
                aria-hidden
                className="pointer-events-none absolute -left-16 -top-20 size-64 rounded-full bg-white/[0.06] blur-3xl"
              />
            }

            {brand.kind === 'transit' ? (
              <>
                {/* Transit layout: IC tag + contactless top, large issuer mark riding low-left */}
                <div className="relative z-10 flex items-start justify-between">
                  <span className="rounded-[4px] border border-current/35 px-1.5 py-0.5 text-[9px] font-medium tracking-[0.14em] opacity-80">
                    IC
                  </span>
                  <ContactlessMark className="size-6 opacity-85" />
                </div>
                <div className="relative z-10 mt-auto">
                  {brand.logo ? (
                    <IssuerMark src={brand.logo} sizeClass={brand.logoSize} />
                  ) : (
                    <span className="text-2xl font-medium tracking-[0.08em] opacity-90">
                      {brand.monogram}
                    </span>
                  )}
                </div>
              </>
            ) : (
              <>
                {/* Payment layout: issuer mark + contactless top, chip mid-left, network bottom-right */}
                <div className="relative z-10 flex items-start justify-between">
                  {brand.logo ? (
                    <IssuerMark src={brand.logo} sizeClass={brand.logoSize} />
                  ) : (
                    <span className="text-[15px] font-medium tracking-[0.12em] opacity-85">
                      {brand.monogram}
                    </span>
                  )}
                  <ContactlessMark className="size-6 shrink-0 opacity-85" />
                </div>

                <div className="relative z-10 mt-auto flex items-end justify-between">
                  <img
                    src={emvChipUrl}
                    alt=""
                    width={82}
                    height={50}
                    draggable={false}
                    className="h-8 w-auto select-none opacity-95 mix-blend-luminosity"
                  />
                  <div className="flex h-8 items-center">
                    <NetworkMark network={network} />
                  </div>
                </div>
              </>
            )}
          </>
        )}
      </div>
    </div>
  )
}
