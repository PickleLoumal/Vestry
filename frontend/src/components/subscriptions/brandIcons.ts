const BRAND_DOMAINS: Record<string, string> = {
  adobe: 'adobe.com',
  anthropic: 'anthropic.com',
  apple: 'apple.com',
  aws: 'aws.amazon.com',
  canva: 'canva.com',
  chatgpt: 'chatgpt.com',
  claude: 'claude.ai',
  codex: 'openai.com',
  cursor: 'cursor.com',
  discord: 'discord.com',
  dropbox: 'dropbox.com',
  figma: 'figma.com',
  gemini: 'gemini.google.com',
  github: 'github.com',
  google: 'google.com',
  googleone: 'one.google.com',
  googleworkspace: 'workspace.google.com',
  icloud: 'icloud.com',
  lastpass: 'lastpass.com',
  linear: 'linear.app',
  linkedin: 'linkedin.com',
  microsoft: 'microsoft.com',
  midjourney: 'midjourney.com',
  netflix: 'netflix.com',
  notion: 'notion.so',
  onepassword: '1password.com',
  openai: 'openai.com',
  perplexity: 'perplexity.ai',
  proton: 'proton.me',
  slack: 'slack.com',
  spotify: 'spotify.com',
  supabase: 'supabase.com',
  telegram: 'telegram.org',
  vercel: 'vercel.com',
  xai: 'x.ai',
  youtube: 'youtube.com',
  youtubepremium: 'youtube.com',
  zoom: 'zoom.us',
}

function normalizeBrandName(name: string): string {
  return name
    .toLowerCase()
    .replace(/&/g, 'and')
    .replace(/[^a-z0-9]+/g, '')
}

export function getSubscriptionBrandDomain(name: string): string | null {
  const normalized = normalizeBrandName(name)
  if (!normalized) return null

  if (BRAND_DOMAINS[normalized]) return BRAND_DOMAINS[normalized]

  const match = Object.entries(BRAND_DOMAINS).find(([key]) => normalized.includes(key))
  return match?.[1] ?? null
}

export function getSubscriptionBrandIconUrl(name: string): string | null {
  const domain = getSubscriptionBrandDomain(name)
  if (!domain) return null
  return `https://www.google.com/s2/favicons?domain=${encodeURIComponent(domain)}&sz=64`
}
