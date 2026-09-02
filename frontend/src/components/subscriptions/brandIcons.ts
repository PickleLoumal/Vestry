interface BrandDefinition {
  domain: string
  aliases: string[]
  dashboardIconSlug?: string
  iconUrl?: string
  appStoreUrl?: string
  presentation?: SubscriptionIconPresentation
}

export type SubscriptionIconPresentation = 'logo' | 'native-app-icon'

const BRAND_DEFINITIONS: BrandDefinition[] = [
  {
    domain: 'one.google.com',
    aliases: ['google one', 'googleone', 'google 1'],
    dashboardIconSlug: 'google-one',
  },
  { domain: 'workspace.google.com', aliases: ['google workspace', 'g suite', 'gsuite'] },
  {
    domain: 'drive.google.com',
    aliases: ['google drive', 'google storage'],
    dashboardIconSlug: 'google-drive',
  },
  { domain: 'meet.google.com', aliases: ['google meet'], dashboardIconSlug: 'google-meet' },
  {
    domain: 'cloud.google.com',
    aliases: ['google cloud', 'gcp'],
    dashboardIconSlug: 'google-cloud',
  },
  {
    domain: 'youtube.com',
    aliases: ['youtube premium', 'youtube music', 'youtube tv', 'youtube'],
    dashboardIconSlug: 'youtube',
  },
  { domain: 'chatgpt.com', aliases: ['chatgpt', 'chat gpt'], dashboardIconSlug: 'chatgpt' },
  {
    domain: 'openai.com',
    aliases: ['codex', 'openai codex'],
    iconUrl: 'https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/codex-color.svg',
    presentation: 'native-app-icon',
  },
  {
    domain: 'openai.com',
    aliases: ['openai', 'open ai', 'openai api', 'openai credits'],
    dashboardIconSlug: 'openai',
  },
  { domain: 'anthropic.com', aliases: ['anthropic'], dashboardIconSlug: 'anthropic' },
  {
    domain: 'claude.ai',
    aliases: ['claude', 'claude ai', 'claude pro', 'claude max'],
    dashboardIconSlug: 'claude-ai',
  },
  {
    domain: 'gemini.google.com',
    aliases: ['gemini', 'gemini advanced', 'google gemini'],
    dashboardIconSlug: 'google-gemini',
  },
  { domain: 'x.ai', aliases: ['xai', 'x ai', 'grok', 'grok ai'] },
  {
    domain: 'perplexity.ai',
    aliases: ['perplexity', 'perplexity ai', 'perplexity pro'],
    dashboardIconSlug: 'perplexity',
  },
  {
    domain: 'midjourney.com',
    aliases: ['midjourney', 'mid journey'],
    dashboardIconSlug: 'midjourney',
  },
  { domain: 'cursor.com', aliases: ['cursor', 'cursor ai', 'cursor pro'] },
  {
    domain: 'github.com',
    aliases: ['github', 'github copilot', 'copilot'],
    dashboardIconSlug: 'github',
  },
  {
    domain: 'figma.com',
    aliases: ['figma', 'figma professional', 'figma pro'],
    dashboardIconSlug: 'figma',
  },
  { domain: 'canva.com', aliases: ['canva', 'canva pro'] },
  { domain: 'notion.so', aliases: ['notion', 'notion ai'], dashboardIconSlug: 'notion' },
  { domain: 'linear.app', aliases: ['linear'], dashboardIconSlug: 'linear' },
  { domain: 'slack.com', aliases: ['slack'], dashboardIconSlug: 'slack' },
  { domain: 'discord.com', aliases: ['discord', 'discord nitro'], dashboardIconSlug: 'discord' },
  { domain: 'zoom.us', aliases: ['zoom'], dashboardIconSlug: 'zoom' },
  { domain: 'telegram.org', aliases: ['telegram'], dashboardIconSlug: 'telegram' },
  {
    domain: 'linkedin.com',
    aliases: ['linkedin', 'linked in', 'linkedin premium'],
    dashboardIconSlug: 'linkedin',
  },
  {
    domain: 'microsoft.com',
    aliases: ['microsoft', 'microsoft 365', 'office 365'],
    dashboardIconSlug: 'microsoft',
  },
  {
    domain: 'onedrive.live.com',
    aliases: ['onedrive', 'one drive'],
    dashboardIconSlug: 'onedrive',
  },
  { domain: 'apple.com', aliases: ['apple', 'apple one'], dashboardIconSlug: 'apple' },
  {
    domain: 'music.apple.com',
    aliases: ['apple music', 'applemusic'],
    appStoreUrl: 'https://apps.apple.com/us/app/apple-music/id1108187390',
  },
  {
    domain: 'tv.apple.com',
    aliases: ['apple tv', 'apple tv+'],
    dashboardIconSlug: 'apple-tv-plus',
  },
  {
    domain: 'icloud.com',
    aliases: ['icloud', 'i cloud', 'icloud storage', 'apple icloud'],
    dashboardIconSlug: 'icloud',
  },
  {
    domain: 'adobe.com',
    aliases: ['adobe', 'creative cloud', 'adobe creative cloud'],
    dashboardIconSlug: 'adobe',
  },
  { domain: 'dropbox.com', aliases: ['dropbox'], dashboardIconSlug: 'dropbox' },
  {
    domain: '1password.com',
    aliases: ['1password', 'onepassword', 'one password'],
    dashboardIconSlug: '1password',
  },
  { domain: 'lastpass.com', aliases: ['lastpass', 'last pass'], dashboardIconSlug: 'lastpass' },
  {
    domain: 'proton.me',
    aliases: ['proton', 'proton mail', 'protonmail', 'proton vpn'],
    dashboardIconSlug: 'proton-mail',
  },
  { domain: 'aws.amazon.com', aliases: ['aws', 'amazon web services'], dashboardIconSlug: 'aws' },
  { domain: 'vercel.com', aliases: ['vercel'], dashboardIconSlug: 'vercel' },
  { domain: 'supabase.com', aliases: ['supabase'], dashboardIconSlug: 'supabase' },
  { domain: 'netflix.com', aliases: ['netflix'], dashboardIconSlug: 'netflix' },
  {
    domain: 'spotify.com',
    aliases: ['spotify', 'spotify premium'],
    appStoreUrl: 'https://apps.apple.com/us/app/spotify-music-and-podcasts/id324684580',
  },
  { domain: 'hulu.com', aliases: ['hulu'], dashboardIconSlug: 'hulu' },
  {
    domain: 'disneyplus.com',
    aliases: ['disney plus', 'disney+', 'disney'],
    dashboardIconSlug: 'disney-plus',
    presentation: 'native-app-icon',
  },
  { domain: 'hbomax.com', aliases: ['hbo max', 'hbomax', 'hbo'], dashboardIconSlug: 'hbo' },
  { domain: 'max.com', aliases: ['max'], dashboardIconSlug: 'max' },
  {
    domain: 'primevideo.com',
    aliases: ['prime video', 'amazon prime video'],
    dashboardIconSlug: 'prime-video',
  },
  { domain: 'amazon.com', aliases: ['amazon prime'], dashboardIconSlug: 'amazon-prime' },
  { domain: 'patreon.com', aliases: ['patreon'], dashboardIconSlug: 'patreon' },
  { domain: 'twitch.tv', aliases: ['twitch', 'twitch turbo'], dashboardIconSlug: 'twitch' },
  {
    domain: 'playstation.com',
    aliases: ['playstation plus', 'ps plus', 'psn'],
    dashboardIconSlug: 'playstation',
  },
  {
    domain: 'xbox.com',
    aliases: ['xbox game pass', 'game pass', 'xbox'],
    dashboardIconSlug: 'xbox',
  },
  {
    domain: 'nintendo.com',
    aliases: ['nintendo switch online', 'nintendo online', 'nintendo'],
    dashboardIconSlug: 'nintendo-switch',
  },
  {
    domain: 'uber.com',
    aliases: ['uber', 'uber one'],
    appStoreUrl: 'https://apps.apple.com/us/app/uber-request-a-ride/id368677368',
  },
  { domain: 'strava.com', aliases: ['strava'], dashboardIconSlug: 'strava' },
  {
    domain: 'duolingo.com',
    aliases: ['duolingo', 'super duolingo'],
    dashboardIconSlug: 'duolingo',
  },
  { domain: 'coursera.org', aliases: ['coursera'], dashboardIconSlug: 'coursera' },
  { domain: 'udemy.com', aliases: ['udemy'], dashboardIconSlug: 'udemy' },
  { domain: 'grammarly.com', aliases: ['grammarly'] },
  {
    domain: 'tradingview.com',
    aliases: ['tradingview', 'trading view'],
    dashboardIconSlug: 'trading-view',
  },
  { domain: 'nordvpn.com', aliases: ['nordvpn', 'nord vpn'], dashboardIconSlug: 'nordvpn' },
  { domain: 'expressvpn.com', aliases: ['expressvpn', 'express vpn'] },
  { domain: 'surfshark.com', aliases: ['surfshark'], dashboardIconSlug: 'surfshark' },
]

const DASHBOARD_ICON_BASE_URL = 'https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/svg'

const DOMAIN_PATTERN =
  /\b(?:https?:\/\/)?(?:www\.)?([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+)(?:\/[^\s]*)?/i

function normalizeHost(host: string): string {
  return host
    .toLowerCase()
    .replace(/^www\./, '')
    .replace(/\.$/, '')
}

function getDomainFromText(value: string): string | null {
  const match = value.match(DOMAIN_PATTERN)
  if (!match?.[1]) return null
  return normalizeHost(match[1])
}

export function getAppStoreAppId(sourceUrl: string | null | undefined): string | null {
  if (!sourceUrl?.trim()) return null

  let parsed: URL
  try {
    parsed = new URL(sourceUrl.trim())
  } catch {
    return null
  }

  const host = normalizeHost(parsed.hostname)
  if (host !== 'apps.apple.com' && host !== 'itunes.apple.com') return null

  const pathId = parsed.pathname
    .split('/')
    .find((segment) => segment.startsWith('id') && /^\d+$/.test(segment.slice(2)))
  if (pathId) return pathId.slice(2)

  const queryId = parsed.searchParams.get('id')
  return queryId && /^\d+$/.test(queryId) ? queryId : null
}

function normalizeAlias(value: string): string {
  return value
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/\+/g, ' plus ')
    .replace(/[^a-z0-9]+/g, ' ')
    .trim()
    .replace(/\s+/g, ' ')
}

function compactAlias(value: string): string {
  return normalizeAlias(value).replace(/\s+/g, '')
}

function hasAliasTokenMatch(normalizedName: string, compactName: string, alias: string): boolean {
  const normalizedAlias = normalizeAlias(alias)
  if (!normalizedAlias) return false

  if (normalizedAlias.includes(' ')) {
    const phrasePattern = new RegExp(`(?:^|\\s)${escapeRegExp(normalizedAlias)}(?:\\s|$)`)
    return phrasePattern.test(normalizedName) || compactName.includes(compactAlias(normalizedAlias))
  }

  return new RegExp(`(?:^|\\s)${escapeRegExp(normalizedAlias)}(?:\\s|$)`).test(normalizedName)
}

function getAliasMatchScore(normalizedName: string, compactName: string, alias: string): number {
  return hasAliasTokenMatch(normalizedName, compactName, alias) ? compactAlias(alias).length : 0
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function matchesBrandDomain(domain: string, brandDomain: string): boolean {
  return domain === brandDomain || domain.endsWith(`.${brandDomain}`)
}

function getBrandByDomain(domain: string | null): BrandDefinition | null {
  if (!domain) return null
  return BRAND_DEFINITIONS.find((brand) => matchesBrandDomain(domain, brand.domain)) ?? null
}

function getBrandByName(name: string): BrandDefinition | null {
  const normalizedName = normalizeAlias(name)
  if (!normalizedName) return null

  const compactName = compactAlias(name)
  let bestMatch: { brand: BrandDefinition; score: number } | null = null

  for (const brand of BRAND_DEFINITIONS) {
    const score = Math.max(
      ...brand.aliases.map((alias) => getAliasMatchScore(normalizedName, compactName, alias))
    )
    if (score > (bestMatch?.score ?? 0)) bestMatch = { brand, score }
  }

  return bestMatch?.brand ?? null
}

export function getSubscriptionBrandDomain(name: string, sourceUrl?: string | null): string | null {
  const directDomain = getDomainFromText(sourceUrl || name)
  if (directDomain) return directDomain

  return getBrandByName(name)?.domain ?? null
}

export function getSubscriptionAppStoreSourceUrl(
  name: string,
  sourceUrl?: string | null
): string | null {
  if (getAppStoreAppId(sourceUrl)) return sourceUrl?.trim() ?? null

  const namedBrand = getBrandByName(name)
  if (namedBrand?.appStoreUrl) return namedBrand.appStoreUrl

  const directBrand = getBrandByDomain(getDomainFromText(sourceUrl || ''))
  return directBrand?.appStoreUrl ?? null
}

export function resolveSubscriptionIconPresentation({
  name,
  sourceUrl,
  iconSource,
}: {
  name: string
  sourceUrl?: string | null
  iconSource?: string | null
}): SubscriptionIconPresentation {
  if (iconSource === 'app_store' || getAppStoreAppId(sourceUrl)) return 'native-app-icon'

  const namedBrand = getBrandByName(name)
  if (namedBrand?.appStoreUrl || namedBrand?.presentation === 'native-app-icon') {
    return 'native-app-icon'
  }

  const directBrand = getBrandByDomain(getDomainFromText(sourceUrl || ''))
  return directBrand?.appStoreUrl || directBrand?.presentation === 'native-app-icon'
    ? 'native-app-icon'
    : 'logo'
}

function getDashboardIconUrl(slug: string): string {
  return `${DASHBOARD_ICON_BASE_URL}/${encodeURIComponent(slug)}.svg`
}

function getBrandIconUrl(brand: BrandDefinition): string | null {
  if (brand.iconUrl) return brand.iconUrl
  if (brand.dashboardIconSlug) return getDashboardIconUrl(brand.dashboardIconSlug)
  return null
}

/**
 * True when the curated asset itself is a full-square native app icon
 * (e.g. Codex, Disney+) that must render full bleed rather than padded.
 */
export function isCuratedNativeAppIconUrl(iconUrl: string): boolean {
  return BRAND_DEFINITIONS.some(
    (brand) => brand.presentation === 'native-app-icon' && getBrandIconUrl(brand) === iconUrl
  )
}

export function getSubscriptionBrandIconUrl(
  name: string,
  sourceUrl?: string | null
): string | null {
  const namedBrand = getBrandByName(name)
  if (getAppStoreAppId(sourceUrl)) {
    return namedBrand ? getBrandIconUrl(namedBrand) : null
  }

  const directDomain = getDomainFromText(sourceUrl || '')
  const directBrand = getBrandByDomain(directDomain)
  if (namedBrand?.appStoreUrl || (!namedBrand && directBrand?.appStoreUrl)) return null
  const brandIconUrl = namedBrand
    ? getBrandIconUrl(namedBrand)
    : directBrand
      ? getBrandIconUrl(directBrand)
      : null
  if (brandIconUrl) return brandIconUrl

  const domain = directDomain ?? namedBrand?.domain ?? getDomainFromText(name)
  if (!domain) return null
  return `https://www.google.com/s2/favicons?domain=${encodeURIComponent(domain)}&sz=64`
}
