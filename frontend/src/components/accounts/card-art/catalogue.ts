import entries from './catalogue.json'

export type CardArtwork = (typeof entries)[number]
export const CARD_ARTWORK = entries
const byId = new Map(entries.map((entry) => [entry.id, entry]))
const englishRegions = new Intl.DisplayNames(['en'], { type: 'region' })
const chineseRegions = new Intl.DisplayNames(['zh-Hans'], { type: 'region' })

export function findCardArtwork(id: string | null | undefined) {
  return id ? byId.get(id) : undefined
}

export function cardArtworkUrl(art: CardArtwork) {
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

export function filterCardArtwork(query: string, country = '', network = '') {
  const terms = query.normalize('NFKC').trim().toLocaleLowerCase().split(/\s+/).filter(Boolean)
  return entries.filter(
    (entry) =>
      (!country || entry.country === country) &&
      (!network || entry.network === network) &&
      terms.every((term) => searchable.get(entry.id)?.includes(term))
  )
}
