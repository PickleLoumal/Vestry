import emvChipUrl from '@/assets/cards/emv-chip.png'
import alipayLogo from '@/assets/cards/issuers/alipay.svg'
import amexLogo from '@/assets/cards/issuers/americanexpress.svg'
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
import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { cn } from '@/lib/utils'
import type { AccountResponse } from '@/shared/api'
import { type CardNetwork, resolveCardNetwork } from './cardNetwork'

/**
 * AccountCardFace — generative wallet-style card art. No copy on the face:
 * the card is identified by its brand color and issuer mark alone, the way
 * Apple Wallet renders provisioned cards.
 *
 * Three-tier resolution, highest available wins:
 *   1. Curated art   — a real card-face image registered for this exact account
 *   2. Issuer brand  — brand gradient + issuer logo as a white silhouette
 *   3. Deterministic — dark tone hashed from the account name + quiet monogram
 *
 * Issuer logos (any color) are rendered through a CSS mask, so every mark
 * lands as the same confident white silhouette regardless of source artwork.
 */

type CardKind = 'payment' | 'transit'

interface CuratedArt {
  /** Case-insensitive substring matched against the account name. */
  match: RegExp
  src: string
}

/**
 * Tier 1 — real card faces. Drop official art into `src/assets/cards/art/`
 * and register it here, e.g.:
 *   { match: /hsbc red/i, src: hsbcRedArtUrl }
 */
const CURATED_ART: CuratedArt[] = []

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
  tier: 'art' | 'issuer' | 'fallback'
  kind: CardKind
  from: string
  to: string
  logo?: string
  logoSize?: string
  artSrc?: string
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

  const art = CURATED_ART.find((entry) => entry.match.test(name))
  const transitByName = TRANSIT_NAME_HINTS.test(haystack)

  const brand = ISSUER_BRANDS.find((entry) =>
    entry.aliases.some((alias) => haystack.includes(alias))
  )

  if (art) {
    return {
      tier: 'art',
      kind: brand?.kind ?? (transitByName ? 'transit' : 'payment'),
      from: brand?.from ?? '#1c1c1f',
      to: brand?.to ?? '#0a0a0c',
      artSrc: art.src,
    }
  }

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
function IssuerMark({ src, sizeClass }: { src: string; sizeClass?: string }) {
  return (
    <img
      src={src}
      alt=""
      draggable={false}
      aria-hidden
      className={cn(
        'select-none object-contain object-left opacity-95 brightness-0 invert',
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

function NetworkMark({ network }: { network: CardNetwork }) {
  if (network === 'visa') {
    return (
      <img
        src={visaLogoUrl}
        alt=""
        draggable={false}
        className="h-4 w-auto select-none opacity-90"
      />
    )
  }
  if (network === 'mastercard') {
    return (
      <img
        src={mastercardSymbolUrl}
        alt=""
        draggable={false}
        className="h-7 w-auto select-none opacity-90"
      />
    )
  }
  return null
}

interface AccountCardFaceProps {
  account: AccountResponse
  className?: string
}

export function AccountCardFace({ account, className }: AccountCardFaceProps) {
  const brand = resolveCardBrand(account)
  const network = resolveCardNetwork(account.card_network, account.name)

  return (
    <div className={cn('relative w-full select-none', className)}>
      {/* Depth: a quiet slab behind the card */}
      <div
        aria-hidden
        className="absolute inset-x-4 -bottom-2 top-6 rounded-2xl bg-zinc-900/20 blur-[2px]"
      />

      <div
        className="relative flex aspect-[1.586] w-full flex-col justify-between overflow-hidden rounded-2xl p-6 text-white shadow-[0_2px_4px_rgba(0,0,0,0.18),0_18px_40px_rgba(0,0,0,0.28)] ring-1 ring-white/10"
        style={{ backgroundImage: `linear-gradient(135deg, ${brand.from}, ${brand.to})` }}
      >
        {/* Tier 1: full-bleed curated card art */}
        {brand.artSrc ? (
          <img
            src={brand.artSrc}
            alt=""
            draggable={false}
            className="absolute inset-0 h-full w-full object-cover"
          />
        ) : (
          <>
            {/* Sheen: one diagonal light pass, no texture noise */}
            <div
              aria-hidden
              className="pointer-events-none absolute inset-0 bg-gradient-to-tr from-white/[0.10] via-white/[0.02] to-transparent"
            />
            {/* Radial glow anchored behind the issuer mark */}
            <div
              aria-hidden
              className="pointer-events-none absolute -left-16 -top-20 size-64 rounded-full bg-white/[0.06] blur-3xl"
            />

            {brand.kind === 'transit' ? (
              <>
                {/* Transit layout: IC tag + contactless top, large issuer mark riding low-left */}
                <div className="relative z-10 flex items-start justify-between">
                  <span className="rounded-[4px] border border-white/35 px-1.5 py-0.5 text-[9px] font-medium tracking-[0.14em] text-white/80">
                    IC
                  </span>
                  <ContactlessMark className="size-6 text-white/85" />
                </div>
                <div className="relative z-10 mt-auto">
                  {brand.logo ? (
                    <IssuerMark src={brand.logo} sizeClass={brand.logoSize} />
                  ) : (
                    <span className="text-2xl font-medium tracking-[0.08em] text-white/90">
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
                    <span className="text-[15px] font-medium tracking-[0.12em] text-white/85">
                      {brand.monogram}
                    </span>
                  )}
                  <ContactlessMark className="size-6 shrink-0 text-white/85" />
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
