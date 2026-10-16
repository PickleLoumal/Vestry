import type { AccountResponse } from '@/shared/api'
import { type CSSProperties, useState } from 'react'
import { AccountCardFrost } from './AccountCardFrost'
import { useAccountArchived } from './AccountArchiveState'
import { CardNetworkLogo } from './CardNetworkLogo'
import { useAccountCardArt } from './accountCardArt'
import {
  cardArtworkImageStyle,
  cardArtworkUrl,
  DEFAULT_CARD_ARTWORK,
  resolveCardArtwork,
} from './card-art/catalogue'
import { resolveCardNetwork } from './cardNetwork'
import './account-card-face.css'

/** Compact account appearance, backed by the same preferences as the full card. */
export function AccountCardThumbnail({
  account,
  width = 30,
  artId,
}: {
  account: Pick<AccountResponse, 'id' | 'name'> & {
    card_network?: string | null
    archived_at?: string | null
  }
  width?: number
  artId?: string | null
}) {
  const archived = useAccountArchived(account)
  const savedArtId = useAccountCardArt(account.id)
  const [failedArtIds, setFailedArtIds] = useState<Set<string>>(() => new Set())
  const selectedArtwork = resolveCardArtwork(artId === undefined ? savedArtId : artId)
  const artwork = failedArtIds.has(selectedArtwork.id) ? DEFAULT_CARD_ARTWORK : selectedArtwork
  const showArtwork = artwork && !failedArtIds.has(artwork.id)

  return (
    <span
      aria-hidden
      data-card-thumbnail={showArtwork ? artwork.id : 'default'}
      data-card-art={showArtwork ? artwork.id : undefined}
      className="account-card-face--vestry account-card-thumbnail relative block aspect-[1.586] shrink-0 overflow-hidden"
      style={
        {
          width,
          '--card-thumbnail-scale': width / 30,
        } as CSSProperties
      }
    >
      {showArtwork ? (
        <img
          src={cardArtworkUrl(artwork)}
          style={cardArtworkImageStyle(artwork)}
          alt=""
          draggable={false}
          decoding="async"
          className="absolute inset-0 size-full object-fill"
          onError={() => setFailedArtIds((ids) => new Set(ids).add(artwork.id))}
        />
      ) : (
        <>
          <span className="absolute left-[10%] top-[18%] h-[5.3%] w-[26.7%] rounded-full bg-background/60" />
          <span className="absolute left-[10%] top-1/2 h-[5.3%] w-[40%] rounded-full bg-background/80" />
          <CardNetworkLogo
            network={resolveCardNetwork(account.card_network, account.name)}
            surface="dark"
            className="absolute bottom-[14%] right-[10%] h-[21.1%] max-w-[26.7%]"
          />
        </>
      )}
      <AccountCardFrost archived={archived} />
    </span>
  )
}
