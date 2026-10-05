import entries from './catalogue.json'
import { readUploadedCardArtwork } from './uploads'

export type CardArtwork = (typeof entries)[number]
export const CARD_ARTWORK = entries
const byId = new Map(entries.map((entry) => [entry.id, entry]))
const englishRegions = new Intl.DisplayNames(['en'], { type: 'region' })
const chineseRegions = new Intl.DisplayNames(['zh-Hans'], { type: 'region' })

export function findCardArtwork(id: string | null | undefined) {
  if (!id) return undefined
  const entry = byId.get(id)
  if (entry) return entry
  const uploaded = readUploadedCardArtwork(id)
  if (!uploaded) return undefined
  return {
    id: uploaded.id,
    name: uploaded.name,
    issuer: 'Your upload',
    issuerEnglish: '',
    country: '',
    network: '',
    source: 'Your upload',
    lowQuality: false,
    discontinued: false,
    file: uploaded.image,
    sourceUrl: '',
  } satisfies CardArtwork
}

export function cardArtworkUrl(art: CardArtwork) {
  if (art.id.startsWith('uploaded:')) return art.file
  return `${import.meta.env.BASE_URL}card-art/cardentify/${art.file}`
}

export function cardArtworkRegion(code: string) {
  return code ? (englishRegions.of(code) ?? code) : 'Unspecified'
}

const searchable = new Map(
  entries.map((entry) => [
    entry.id,
    [
      entry.name,
      entry.issuer,
      entry.issuerEnglish,
      entry.network,
      entry.source,
      entry.country,
      cardArtworkRegion(entry.country),
      entry.country ? chineseRegions.of(entry.country) : '',
    ]
      .join(' ')
      .normalize('NFKC')
      .toLocaleLowerCase(),
  ])
)

export function filterCardArtwork(
  query: string,
  country = '',
  network = '',
  selectedId?: string | null
) {
  const terms = query.normalize('NFKC').trim().toLocaleLowerCase().split(/\s+/).filter(Boolean)
  const selected = findCardArtwork(selectedId)
  const artwork = selected?.id.startsWith('uploaded:') ? [selected, ...entries] : entries
  return artwork.filter(
    (entry) =>
      (!country || entry.country === country) &&
      (!network || entry.network === network) &&
      terms.every((term) =>
        (searchable.get(entry.id) ?? entry.name.normalize('NFKC').toLocaleLowerCase()).includes(
          term
        )
      )
  )
}
