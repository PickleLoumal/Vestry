import { pluginForSource } from '@/lib/pluginPresentation'
import { Globe02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import { cn } from '@/lib/utils'

export function sourceFaviconUrl(source: string): string | undefined {
  try {
    const url = new URL(source.includes('://') ? source : `https://${source}`)
    if (!['http:', 'https:'].includes(url.protocol) || !url.hostname || url.username || url.password) return undefined
    // Preserve the exact host (including www/subdomains); use one cache key at 2x size.
    return `https://www.google.com/s2/favicons?domain=${encodeURIComponent(url.hostname)}&sz=32`
  } catch {
    return undefined
  }
}

/** Radix owns cached-image detection, source changes, and loading/error fallback. */
export function SourceFavicon({ domain, className }: { domain: string; className?: string }) {
  const plugin = pluginForSource(domain)
  if (plugin) return <img src={plugin.logo} alt="" aria-hidden="true" className={cn('inline-flex size-4 shrink-0 object-contain', className)} />
  const src = sourceFaviconUrl(domain)
  return (
    <Avatar key={src ?? 'no-source'} aria-hidden="true"
      className={cn('inline-flex size-4 items-center justify-center overflow-hidden rounded-full bg-transparent', className)}>
      <AvatarImage src={src} alt="" width={16} height={16}
        decoding="async" referrerPolicy="no-referrer" className="object-contain" />
      <AvatarFallback className="rounded-full bg-transparent text-muted-foreground">
        <HugeiconsIcon icon={Globe02Icon} size={14} />
      </AvatarFallback>
    </Avatar>
  )
}
