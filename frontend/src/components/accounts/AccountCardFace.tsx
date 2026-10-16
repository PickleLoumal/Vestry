import { cn } from '@/lib/utils'
import type { AccountResponse } from '@/shared/api'
import { type ReactNode, type Ref, useState } from 'react'
import { Link } from 'react-router'
import { AccountBalancePrivacy } from './AccountBalancePrivacy'
import { useAccountArchived } from './AccountArchiveState'
import { AccountCardFrost } from './AccountCardFrost'
import { AccountCardNumberCharacters } from './AccountCardNumberCharacters'
import { CardNetworkLogo } from './CardNetworkLogo'
import { useAccountCardArt } from './accountCardArt'
import {
  cardArtworkImageStyle,
  cardArtworkUrl,
  DEFAULT_CARD_ARTWORK,
  resolveCardArtwork,
} from './card-art/catalogue'
import { type CardNetwork, resolveCardNetwork } from './cardNetwork'
import './account-card-face.css'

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
  artId,
  animateBalance,
  artworkOnly = false,
}: AccountCardFaceProps) {
  const [failedArtIds, setFailedArtIds] = useState<Set<string>>(() => new Set())
  const selectedArtwork = resolveCardArtwork(artId)
  const artwork = failedArtIds.has(selectedArtwork.id) ? DEFAULT_CARD_ARTWORK : selectedArtwork
  const showArtwork = side === 'front' && artwork && !failedArtIds.has(artwork.id)
  const network = resolveCardNetwork(account.card_network, account.name)
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: Keyboard activation is owned by the native title button, not a second focusable card container.
    <div
      data-card-surface="vestry"
      data-card-artwork-only={artworkOnly || undefined}
      data-card-side={side}
      data-card-art={showArtwork ? artwork.id : undefined}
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
        'account-card-face--vestry relative flex aspect-[1.586] flex-col justify-between gap-4 overflow-hidden p-5',
        onOpenDetails && 'cursor-pointer',
        className
      )}
    >
      {showArtwork && (
        <>
          <img
            src={cardArtworkUrl(artwork)}
            style={cardArtworkImageStyle(artwork)}
            alt=""
            draggable={false}
            className="account-card-art-image"
            onError={() => setFailedArtIds((ids) => new Set(ids).add(artwork.id))}
          />
          {!artworkOnly && <div className="account-card-art-shade" aria-hidden />}
        </>
      )}
      {!artworkOnly && (
        <>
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
                <AccountCardNumberCharacters
                  value={`•••• •••• •••• ${account.card_last4 || '••••'}`}
                />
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
        </>
      )}
      {artworkOnly &&
        !showArtwork &&
        (side === 'front' ? (
          <div className="flex justify-end">
            <NetworkMark network={network} mono />
          </div>
        ) : (
          <>
            <div className="account-card-back-stripe" aria-hidden />
            <div className="absolute bottom-[10%] left-[6%] right-[6%] whitespace-nowrap text-[4cqw] tracking-wider">
              <AccountCardNumberCharacters
                value={`•••• •••• •••• ${account.card_last4 || '••••'}`}
              />
            </div>
          </>
        ))}
      <AccountCardFrost archived={frozen ?? !!account.archived_at} />
      {overlay}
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
  artId,
  animateBalance,
  artworkOnly,
}: AccountCardFaceProps) {
  const archived = useAccountArchived(account)
  const savedArtId = useAccountCardArt(account.id)
  const [failedArtIds, setFailedArtIds] = useState<Set<string>>(() => new Set())
  const selectedArtwork = resolveCardArtwork(artId === undefined ? savedArtId : artId)
  const artwork = failedArtIds.has(selectedArtwork.id) ? DEFAULT_CARD_ARTWORK : selectedArtwork
  const artSrc = artwork && !failedArtIds.has(artwork.id) ? cardArtworkUrl(artwork) : undefined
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
        frozen={frozen ?? archived}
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
          'relative isolate flex aspect-[1.586] w-full flex-col justify-between overflow-hidden rounded-2xl p-6',
          'text-white shadow-[0_2px_4px_rgba(0,0,0,0.18),0_18px_40px_rgba(0,0,0,0.28)] ring-1 ring-white/10'
        )}
        style={{ backgroundColor: '#3A2C22' }}
      >
        {artSrc && (
          <img
            src={artSrc}
            style={cardArtworkImageStyle(artwork)}
            alt=""
            draggable={false}
            className="absolute inset-0 h-full w-full object-contain"
            onError={() => setFailedArtIds((ids) => new Set(ids).add(artwork.id))}
          />
        )}
        <AccountCardFrost archived={frozen ?? archived} />
      </div>
    </div>
  )
}
