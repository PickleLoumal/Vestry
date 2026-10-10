import type { CSSProperties } from 'react'
import entries from './catalogue.json'
import { readUploadedCardArtwork } from './uploads'

export type CardArtwork = (typeof entries)[number] & {
  /** Visible card bounds within a transparent PNG: x, y, width, height, image width, image height. */
  frame?: readonly [number, number, number, number, number, number]
}
export const VESTRY_CARD_ARTWORK: CardArtwork[] = [
  {
    id: 'vestry:cotton',
    name: 'Cotton',
    file: '01-cotton.png',
  },
  {
    id: 'vestry:umber',
    name: 'Umber',
    file: '02-umber.png',
    frame: [92, 78, 1397, 833, 1579, 996],
  },
  {
    id: 'vestry:facets',
    name: 'Facets',
    file: '04-facets.png',
  },
].map((entry) => ({
  ...entry,
  frame: entry.frame as CardArtwork['frame'],
  issuer: 'Vestry',
  issuerEnglish: 'Vestry',
  country: '',
  network: '',
  source: 'Vestry',
  lowQuality: false,
  discontinued: false,
  sourceUrl: '',
}))
export const DEFAULT_CARD_ARTWORK = VESTRY_CARD_ARTWORK[2]
export const PAYMENT_CARD_ARTWORK: CardArtwork[] = [
  {
    id: 'wallet:wechat-pay',
    name: '微信支付',
    issuerEnglish: 'WeChat Pay',
    network: 'WeChat Pay',
    file: '01-wechat-pay.png',
  },
  {
    id: 'wallet:alipay',
    name: '支付宝',
    issuerEnglish: 'Alipay',
    network: 'Alipay',
    file: '02-alipay.png',
  },
  {
    id: 'wallet:huabei',
    name: '花呗',
    issuerEnglish: 'Huabei',
    network: '',
    file: '03-huabei.png',
  },
].map((entry) => ({
  ...entry,
  issuer: entry.name,
  country: 'CN',
  source: 'Custom design',
  lowQuality: false,
  discontinued: false,
  sourceUrl: '',
}))
export const CARD_ARTWORK: CardArtwork[] = [
  ...VESTRY_CARD_ARTWORK,
  ...PAYMENT_CARD_ARTWORK,
  ...entries,
]
const byId = new Map(CARD_ARTWORK.map((entry) => [entry.id, entry]))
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

export function resolveCardArtwork(id: string | null | undefined): CardArtwork {
  return findCardArtwork(id) ?? DEFAULT_CARD_ARTWORK
}

export function cardArtworkUrl(art: CardArtwork) {
  if (art.id.startsWith('uploaded:')) return art.file
  if (art.id.startsWith('vestry:')) return `${import.meta.env.BASE_URL}card-art/vestry/${art.file}`
  if (art.id.startsWith('wallet:')) return `${import.meta.env.BASE_URL}card-art/wallets/${art.file}`
  return `${import.meta.env.BASE_URL}card-art/cardentify/${art.file}`
}

/** Crop only the export margin; use the same card viewport in every surface. */
export function cardArtworkImageStyle(art: CardArtwork | undefined): CSSProperties | undefined {
  if (!art?.frame) return undefined
  const [x, y, width, height, imageWidth, imageHeight] = art.frame
  return {
    position: 'absolute',
    left: `${(-x / width) * 100}%`,
    top: `${(-y / height) * 100}%`,
    width: `${(imageWidth / width) * 100}%`,
    height: `${(imageHeight / height) * 100}%`,
    right: 'auto',
    bottom: 'auto',
    maxWidth: 'none',
    objectFit: 'fill',
  }
}

export function cardArtworkRegion(code: string) {
  return code ? (englishRegions.of(code) ?? code) : 'Unspecified'
}

const searchable = new Map(
  CARD_ARTWORK.map((entry) => [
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
  const artwork = selected?.id.startsWith('uploaded:') ? [selected, ...CARD_ARTWORK] : CARD_ARTWORK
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
