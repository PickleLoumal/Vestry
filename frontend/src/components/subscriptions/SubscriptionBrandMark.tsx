import { cn } from '@/lib/utils'
import { useEffect, useMemo, useState } from 'react'
import {
  getCachedSubscriptionAppStoreArtwork,
  lookupSubscriptionAppStoreArtworkCached,
} from './api'
import { getAppStoreAppId, getSubscriptionBrandIconUrl } from './brandIcons'
import { getSubscriptionIconPresentation } from './iconPresentation'
import { getBrandTone, getMonogram } from './utils'

interface SubscriptionBrandMarkProps {
  name: string
  sourceUrl?: string | null
  iconKey?: string | null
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

const FULL_BLEED_ICON_MARKERS = [
  '/disney-plus.svg',
  '@lobehub/icons-static-svg@latest/icons/codex-color.svg',
]

function shouldRenderFullBleed(iconUrl: string | null): boolean {
  if (!iconUrl) return false
  return FULL_BLEED_ICON_MARKERS.some((marker) => iconUrl.includes(marker))
}

export function SubscriptionBrandMark({
  name,
  sourceUrl,
  iconUrl: storedIconUrl,
  size = 'md',
  dimmed = false,
  className,
}: SubscriptionBrandMarkProps) {
  const tone = getBrandTone(name)
  const monogram = getMonogram(name)
  const dims = SIZE_MAP[size]
  const appStoreUrl = getAppStoreAppId(sourceUrl) ? sourceUrl : null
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
  const iconUrl = storedIconUrl ?? curatedIconUrl ?? fallbackIconUrl ?? cachedAppStoreIconUrl
  const [failedIconUrl, setFailedIconUrl] = useState<string | null>(null)
  const shouldShowIcon = iconUrl !== null && failedIconUrl !== iconUrl
  const isCuratedIcon =
    iconUrl?.includes('/dashboard-icons/') || iconUrl?.includes('@lobehub/') || false
  const [detectedPresentation, setDetectedPresentation] = useState<'logo' | 'native-app-icon'>(
    'logo'
  )
  const fullBleedIcon = shouldRenderFullBleed(iconUrl) || detectedPresentation === 'native-app-icon'

  useEffect(() => {
    setCachedAppStoreIconUrl(getCachedSubscriptionAppStoreArtwork(appStoreUrl))
    if (!appStoreUrl || storedIconUrl || fallbackIconUrl) return

    let cancelled = false
    lookupSubscriptionAppStoreArtworkCached(appStoreUrl).then((artworkUrl) => {
      if (!cancelled) setCachedAppStoreIconUrl(artworkUrl)
    })

    return () => {
      cancelled = true
    }
  }, [appStoreUrl, fallbackIconUrl, storedIconUrl])

  useEffect(() => {
    setDetectedPresentation('logo')
    if (!iconUrl || !isCuratedIcon || !iconUrl.toLowerCase().includes('.svg')) return

    let cancelled = false
    getSubscriptionIconPresentation(iconUrl).then((presentation) => {
      if (!cancelled) setDetectedPresentation(presentation)
    })

    return () => {
      cancelled = true
    }
  }, [iconUrl, isCuratedIcon])

  return (
    <span
      aria-hidden="true"
      className={cn(
        'flex shrink-0 select-none items-center justify-center font-medium leading-none tabular-nums',
        'overflow-hidden tracking-[0.04em] shadow-[0_1px_2px_rgba(24,24,27,0.08),0_8px_18px_rgba(24,24,27,0.08),inset_0_0_0_1px_rgba(24,24,27,0.08)] transition-opacity duration-200',
        dims.box,
        dims.radius,
        dimmed && 'opacity-50',
        className
      )}
      style={{
        backgroundColor: shouldShowIcon ? '#ffffff' : tone.bg,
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
            fullBleedIcon
              ? 'h-full w-full object-cover'
              : isCuratedIcon
                ? ['object-contain', dims.icon]
                : 'h-full w-full object-cover'
          )}
          onError={() => setFailedIconUrl(iconUrl)}
        />
      ) : (
        monogram
      )}
    </span>
  )
}
