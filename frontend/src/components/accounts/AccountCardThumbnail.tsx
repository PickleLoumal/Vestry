import type { AccountResponse } from '@/shared/api'
import { type CSSProperties, useState } from 'react'
import { CardNetworkLogo } from './CardNetworkLogo'
import { useAccountCardArt } from './accountCardArt'
import { ACCOUNT_CARD_COLORS, useAccountCardColor } from './accountCardColor'
import { cardArtworkUrl, findCardArtwork } from './card-art/catalogue'
import { resolveCardNetwork } from './cardNetwork'
import './account-card-face.css'

/** Compact account appearance, backed by the same preferences as the full card. */
export function AccountCardThumbnail({ account, width = 30 }: { account: Pick<AccountResponse, 'id' | 'name' | 'card_network'>; width?: number }) {
  const artId = useAccountCardArt(account.id)
  const [color] = useAccountCardColor(account.id)
  const [failedArtId, setFailedArtId] = useState<string | null>(null)
  const artwork = findCardArtwork(artId)
  const showArtwork = artwork && artwork.id !== failedArtId

  return (
    <span
      aria-hidden
      data-card-thumbnail={showArtwork ? artwork.id : 'default'}
      data-card-art={showArtwork ? artwork.id : undefined}
      className="account-card-face--vestry account-card-thumbnail relative block aspect-[1.586] shrink-0 overflow-hidden"
      style={
        {
          width,
          '--card-face-color': ACCOUNT_CARD_COLORS.find((entry) => entry.id === color)?.value,
        } as CSSProperties
      }
    >
      {showArtwork ? (
        <img
          src={cardArtworkUrl(artwork)}
          alt=""
          draggable={false}
          decoding="async"
          className="absolute inset-0 size-full object-fill"
          onError={() => setFailedArtId(artwork.id)}
        />
      ) : (
        <>
          <span className="absolute left-[10%] top-[18%] h-px w-2 rounded-full bg-white/60" />
          <span className="absolute left-[10%] top-1/2 h-px w-3 rounded-full bg-white/80" />
          <CardNetworkLogo
            network={resolveCardNetwork(account.card_network, account.name)}
            surface="dark"
            className="absolute bottom-[14%] right-[10%] h-[4px] max-w-2"
          />
        </>
      )}
    </span>
  )
}
