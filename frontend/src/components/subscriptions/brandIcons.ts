interface BrandDefinition {
  domain: string
  aliases: string[]
}

const BRAND_DEFINITIONS: BrandDefinition[] = [
  { domain: 'one.google.com', aliases: ['google one', 'googleone', 'google 1'] },
  { domain: 'workspace.google.com', aliases: ['google workspace', 'g suite', 'gsuite'] },
  { domain: 'drive.google.com', aliases: ['google drive', 'google storage'] },
  { domain: 'meet.google.com', aliases: ['google meet'] },
  { domain: 'cloud.google.com', aliases: ['google cloud', 'gcp'] },
  { domain: 'youtube.com', aliases: ['youtube premium', 'youtube music', 'youtube tv', 'youtube'] },
  { domain: 'chatgpt.com', aliases: ['chatgpt', 'chat gpt'] },
  {
    domain: 'openai.com',
    aliases: ['openai', 'open ai', 'codex', 'openai codex', 'openai api', 'openai credits'],
  },
  { domain: 'anthropic.com', aliases: ['anthropic'] },
  { domain: 'claude.ai', aliases: ['claude', 'claude ai', 'claude pro', 'claude max'] },
  { domain: 'gemini.google.com', aliases: ['gemini', 'gemini advanced', 'google gemini'] },
  { domain: 'x.ai', aliases: ['xai', 'x ai', 'grok', 'grok ai'] },
  { domain: 'perplexity.ai', aliases: ['perplexity', 'perplexity ai', 'perplexity pro'] },
  { domain: 'midjourney.com', aliases: ['midjourney', 'mid journey'] },
  { domain: 'cursor.com', aliases: ['cursor', 'cursor ai', 'cursor pro'] },
  { domain: 'github.com', aliases: ['github', 'github copilot', 'copilot'] },
  { domain: 'figma.com', aliases: ['figma', 'figma professional', 'figma pro'] },
  { domain: 'canva.com', aliases: ['canva', 'canva pro'] },
  { domain: 'notion.so', aliases: ['notion', 'notion ai'] },
  { domain: 'linear.app', aliases: ['linear'] },
  { domain: 'slack.com', aliases: ['slack'] },
  { domain: 'discord.com', aliases: ['discord', 'discord nitro'] },
  { domain: 'zoom.us', aliases: ['zoom'] },
  { domain: 'telegram.org', aliases: ['telegram'] },
  { domain: 'linkedin.com', aliases: ['linkedin', 'linked in', 'linkedin premium'] },
  { domain: 'microsoft.com', aliases: ['microsoft', 'microsoft 365', 'office 365'] },
  { domain: 'onedrive.live.com', aliases: ['onedrive', 'one drive'] },
  { domain: 'apple.com', aliases: ['apple', 'apple one'] },
  { domain: 'music.apple.com', aliases: ['apple music'] },
  { domain: 'tv.apple.com', aliases: ['apple tv', 'apple tv+'] },
  { domain: 'icloud.com', aliases: ['icloud', 'i cloud', 'icloud storage', 'apple icloud'] },
  { domain: 'adobe.com', aliases: ['adobe', 'creative cloud', 'adobe creative cloud'] },
  { domain: 'dropbox.com', aliases: ['dropbox'] },
  { domain: '1password.com', aliases: ['1password', 'onepassword', 'one password'] },
  { domain: 'lastpass.com', aliases: ['lastpass', 'last pass'] },
  { domain: 'proton.me', aliases: ['proton', 'proton mail', 'protonmail', 'proton vpn'] },
  { domain: 'aws.amazon.com', aliases: ['aws', 'amazon web services'] },
  { domain: 'vercel.com', aliases: ['vercel'] },
  { domain: 'supabase.com', aliases: ['supabase'] },
  { domain: 'netflix.com', aliases: ['netflix'] },
  { domain: 'spotify.com', aliases: ['spotify', 'spotify premium'] },
  { domain: 'hulu.com', aliases: ['hulu'] },
  { domain: 'disneyplus.com', aliases: ['disney plus', 'disney+', 'disney'] },
  { domain: 'hbomax.com', aliases: ['hbo max', 'hbomax', 'hbo'] },
  { domain: 'max.com', aliases: ['max'] },
  { domain: 'primevideo.com', aliases: ['prime video', 'amazon prime video'] },
  { domain: 'amazon.com', aliases: ['amazon prime'] },
  { domain: 'patreon.com', aliases: ['patreon'] },
  { domain: 'twitch.tv', aliases: ['twitch', 'twitch turbo'] },
  { domain: 'playstation.com', aliases: ['playstation plus', 'ps plus', 'psn'] },
  { domain: 'xbox.com', aliases: ['xbox game pass', 'game pass', 'xbox'] },
  { domain: 'nintendo.com', aliases: ['nintendo switch online', 'nintendo online', 'nintendo'] },
  { domain: 'strava.com', aliases: ['strava'] },
  { domain: 'duolingo.com', aliases: ['duolingo', 'super duolingo'] },
  { domain: 'coursera.org', aliases: ['coursera'] },
  { domain: 'udemy.com', aliases: ['udemy'] },
  { domain: 'grammarly.com', aliases: ['grammarly'] },
  { domain: 'tradingview.com', aliases: ['tradingview', 'trading view'] },
  { domain: 'nordvpn.com', aliases: ['nordvpn', 'nord vpn'] },
  { domain: 'expressvpn.com', aliases: ['expressvpn', 'express vpn'] },
  { domain: 'surfshark.com', aliases: ['surfshark'] },
]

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

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

export function getSubscriptionBrandDomain(name: string, sourceUrl?: string | null): string | null {
  const directDomain = getDomainFromText(sourceUrl || name)
  if (directDomain) return directDomain

  const normalizedName = normalizeAlias(name)
  if (!normalizedName) return null

  const compactName = compactAlias(name)
  const match = BRAND_DEFINITIONS.find((brand) =>
    brand.aliases.some((alias) => hasAliasTokenMatch(normalizedName, compactName, alias))
  )

  return match?.domain ?? null
}

export function getSubscriptionBrandIconUrl(
  name: string,
  sourceUrl?: string | null
): string | null {
  if (getAppStoreAppId(sourceUrl)) return null

  const domain = getSubscriptionBrandDomain(name, sourceUrl)
  if (!domain) return null
  return `https://www.google.com/s2/favicons?domain=${encodeURIComponent(domain)}&sz=64`
}
