import { cn } from '@/lib/utils'
import { useEffect, useMemo, useState } from 'react'
import {
  getCachedSubscriptionAppStoreArtwork,
  lookupSubscriptionAppStoreArtworkCached,
} from './api'
import {
  getSubscriptionAppStoreSourceUrl,
  getSubscriptionBrandIconUrl,
  resolveSubscriptionIconPresentation,
} from './brandIcons'
import { getBrandTone, getMonogram } from './utils'

interface SubscriptionBrandMarkProps {
  name: string
  sourceUrl?: string | null
  iconSource?: string | null
  iconUrl?: string | null
  size?: 'sm' | 'md' | 'lg'
  dimmed?: boolean
  className?: string
}

const SIZE_MAP = {
  sm: { box: 'h-6 w-6 text-[8px]', icon: 'h-full w-full p-[3px]', radius: 'rounded-md' },
  md: { box: 'h-8 w-8 text-[10px]', icon: 'h-full w-full p-1', radius: 'rounded-lg' },
  lg: { box: 'h-10 w-10 text-[11px]', icon: 'h-full w-full p-1.5', radius: 'rounded-xl' },
} as const

export function SubscriptionBrandMark({
  name,
  sourceUrl,
  iconSource,
  iconUrl: storedIconUrl,
  size = 'md',
  dimmed = false,
  className,
}: SubscriptionBrandMarkProps) {
  const tone = getBrandTone(name)
  const monogram = getMonogram(name)
  const dims = SIZE_MAP[size]
  const appStoreUrl = getSubscriptionAppStoreSourceUrl(name, sourceUrl)
  const prefersCanonicalAppStoreArtwork = Boolean(getSubscriptionAppStoreSourceUrl(name))
  const fallbackIconUrl = useMemo(
    () => getSubscriptionBrandIconUrl(name, sourceUrl),
    [name, sourceUrl]
  )
  const [cachedAppStoreIconUrl, setCachedAppStoreIconUrl] = useState<string | null>(() =>
    getCachedSubscriptionAppStoreArtwork(appStoreUrl)
  )
  const curatedIconUrl =
    fallbackIconUrl?.includes('/dashboard-icons/') || fallbackIconUrl?.includes('@lobehub/')
      ? fallbackIconUrl
      : null
  const iconUrl =
    (prefersCanonicalAppStoreArtwork ? cachedAppStoreIconUrl : null) ??
    storedIconUrl ??
    curatedIconUrl ??
    fallbackIconUrl ??
    cachedAppStoreIconUrl
  const [failedIconUrl, setFailedIconUrl] = useState<string | null>(null)
  const shouldShowIcon = iconUrl !== null && failedIconUrl !== iconUrl
  const presentation = resolveSubscriptionIconPresentation({ name, sourceUrl, iconSource })

  useEffect(() => {
    setCachedAppStoreIconUrl(getCachedSubscriptionAppStoreArtwork(appStoreUrl))
    if (!appStoreUrl || (!prefersCanonicalAppStoreArtwork && (storedIconUrl || fallbackIconUrl))) {
      return
    }

    let cancelled = false
    lookupSubscriptionAppStoreArtworkCached(appStoreUrl).then((artworkUrl) => {
      if (!cancelled) setCachedAppStoreIconUrl(artworkUrl)
    })

    return () => {
      cancelled = true
    }
  }, [appStoreUrl, fallbackIconUrl, prefersCanonicalAppStoreArtwork, storedIconUrl])

  return (
    <span
      aria-hidden="true"
      className={cn(
        'flex shrink-0 select-none items-center justify-center font-medium leading-none tabular-nums',
        'overflow-hidden tracking-[0.04em] transition-opacity duration-200',
        dims.box,
        dims.radius,
        dimmed && 'opacity-50',
        className
      )}
      style={{
        backgroundColor: shouldShowIcon ? 'transparent' : tone.bg,
        color: tone.ink,
      }}
    >
      {shouldShowIcon ? (
        <img
          src={iconUrl}
          alt=""
          loading="lazy"
          decoding="async"
          className={cn(
            presentation === 'native-app-icon'
              ? 'h-full w-full object-cover'
              : ['object-contain', dims.icon]
          )}
          onError={() => setFailedIconUrl(iconUrl)}
        />
      ) : (
        monogram
      )}
    </span>
  )
}
