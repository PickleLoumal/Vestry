import { useState } from 'react'
import { AccountCardThumbnail } from './AccountCardThumbnail'
import { setAccountCardArt, useAccountCardArt } from './accountCardArt'
import { resolveCardArtwork, VESTRY_CARD_ARTWORK } from './card-art/catalogue'

export function AccountCardPresetPicker({
  accountId,
  value,
  onChange,
}: {
  accountId: string
  value?: string | null
  onChange?: (id: string) => void
}) {
  const savedValue = useAccountCardArt(accountId)
  const selectedId = resolveCardArtwork(value === undefined ? savedValue : value).id
  const [error, setError] = useState<string | null>(null)
  return (
    <div className="my-3">
      <fieldset className="flex justify-center gap-1.5 border-0 p-0" aria-label="Vestry card faces">
        {VESTRY_CARD_ARTWORK.map((art) => (
          <button
            key={art.id}
            type="button"
            aria-label={`${art.name} card face`}
            title={art.name}
            aria-pressed={selectedId === art.id}
            className="flex h-11 items-center justify-center rounded-lg p-1 transition-colors hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-muted-foreground aria-pressed:outline aria-pressed:outline-1 aria-pressed:outline-muted-foreground"
            onClick={() => {
              try {
                if (onChange) onChange(art.id)
                else setAccountCardArt(accountId, art.id)
                setError(null)
              } catch (cause) {
                setError(
                  cause instanceof Error ? cause.message : 'Unable to save your card design.'
                )
              }
            }}
          >
            <AccountCardThumbnail
              account={{ id: accountId, name: art.name }}
              artId={art.id}
              width={44}
            />
          </button>
        ))}
      </fieldset>
      {error && (
        <p role="alert" className="mt-2 text-center text-xs text-red-ink">
          {error}
        </p>
      )}
    </div>
  )
}
