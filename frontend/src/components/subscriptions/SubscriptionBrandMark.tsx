import { cn } from '@/lib/utils'
import { type ReactNode, useEffect, useMemo, useState } from 'react'
import {
  getCachedSubscriptionAppStoreArtwork,
  lookupSubscriptionAppStoreArtworkCached,
} from './api'
import {
  type SubscriptionIconPresentation,
  getSubscriptionAppStoreSourceUrl,
  getSubscriptionBrandIconUrl,
  isCuratedNativeAppIconUrl,
  resolveSubscriptionIconPresentation,
} from './brandIcons'
import { measureNativeArtwork } from './nativeArtwork'
import { getBrandTone, getMonogram } from './utils'
import '@/components/ui/button-surface.css'
import './subscription-brand.css'

interface SubscriptionBrandMarkProps {
  name: string
  fallback?: ReactNode
  sourceUrl?: string | null
  iconSource?: string | null
  iconUrl?: string | null
  iconPresentation?: SubscriptionIconPresentation
  size?: 'sm' | 'md' | 'lg'
  dimmed?: boolean
  className?: string
}

const SIZE_MAP = {
  sm: { box: 'size-6 text-[8px]', iconPad: 'p-[3px]' },
  md: { box: 'size-8 text-[10px]', iconPad: 'p-1' },
  lg: { box: 'size-10 text-[11px]', iconPad: 'p-1.5' },
} as const

/** Preserve the 24px list icon's 8px corner proportion at every size. */
const MARK_RADIUS = 'rounded-[33.333%]'

function resolveEffectivePresentation(iconUrl: string | null): SubscriptionIconPresentation {
  // Presentation follows the asset on screen. Full-square assets fill the
  // tile (like an iOS home-screen icon); transparent glyph logos stay
  // contained with padding.
  if (!iconUrl) return 'logo'
  // App Store artwork is an app tile; Mac assets may include transparent margins.
  if (/mzstatic\.com/i.test(iconUrl)) return 'native-app-icon'
  // Square raster favicons behave like miniature app icons.
  if (iconUrl.includes('google.com/s2/favicons')) return 'native-app-icon'
  // Curated SVGs explicitly flagged as full-square native icons.
  if (isCuratedNativeAppIconUrl(iconUrl)) return 'native-app-icon'
  return 'logo'
}

export function SubscriptionBrandMark({
  name,
  sourceUrl,
  iconSource,
  iconUrl: storedIconUrl,
  iconPresentation,
  size = 'md',
  dimmed = false,
  fallback,
  className,
}: SubscriptionBrandMarkProps) {
  const tone = getBrandTone(name)
  const monogram = getMonogram(name)
  const dims = SIZE_MAP[size]
  const appStoreUrl = getSubscriptionAppStoreSourceUrl(name, sourceUrl)
  const declaredPresentation = resolveSubscriptionIconPresentation({
    name,
    sourceUrl,
    iconSource,
  })
  const prefersAppStoreArtwork = declaredPresentation === 'native-app-icon' || Boolean(appStoreUrl)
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

  // Prefer App Store artwork whenever this mark is a native app identity.
  const iconUrl =
    (prefersAppStoreArtwork ? cachedAppStoreIconUrl : null) ??
    storedIconUrl ??
    curatedIconUrl ??
    fallbackIconUrl ??
    cachedAppStoreIconUrl

  const [failedIconUrl, setFailedIconUrl] = useState<string | null>(null)
  const [artworkFit, setArtworkFit] = useState<{ url: string; transform?: string } | null>(null)
  const shouldShowIcon = iconUrl !== null && failedIconUrl !== iconUrl
  const presentation = shouldShowIcon
    ? (iconPresentation ?? resolveEffectivePresentation(iconUrl))
    : 'logo'
  const isNative = presentation === 'native-app-icon'
  const isAppStoreArtwork = Boolean(iconUrl && /mzstatic\.com/i.test(iconUrl))

  useEffect(() => {
    setCachedAppStoreIconUrl(getCachedSubscriptionAppStoreArtwork(appStoreUrl))
    if (!appStoreUrl) return

    let cancelled = false
    lookupSubscriptionAppStoreArtworkCached(appStoreUrl).then((artworkUrl) => {
      if (!cancelled) setCachedAppStoreIconUrl(artworkUrl)
    })

    return () => {
      cancelled = true
    }
  }, [appStoreUrl])

  if (!shouldShowIcon && fallback !== undefined) return <>{fallback}</>

  return (
    <span
      aria-hidden="true"
      data-icon-presentation={shouldShowIcon ? presentation : 'monogram'}
      className={cn(
        'relative flex shrink-0 select-none items-center justify-center font-medium leading-none tabular-nums',
        'tracking-[0.04em] transition-opacity duration-200',
        dims.box,
        dimmed && 'opacity-50',
        'vestry-fluid-label subscription-glass-brand',
        className,
        // Re-assert the unified mask after `className` so per-callsite size
        // overrides cannot swap in a different radius.
        'overflow-hidden',
        MARK_RADIUS
      )}
      style={{
        backgroundColor: shouldShowIcon
          ? !isNative
            ? 'rgb(244 247 249 / 85%)'
            : 'transparent'
          : tone.bg,
        color: tone.ink,
      }}
    >
      {shouldShowIcon ? (
        <img
          src={iconUrl}
          alt=""
          loading="lazy"
          decoding="async"
          crossOrigin={isAppStoreArtwork ? 'anonymous' : undefined}
          style={{ transform: artworkFit?.url === iconUrl ? artworkFit.transform : undefined }}
          onLoad={
            isAppStoreArtwork
              ? (event) =>
                  setArtworkFit({
                    url: iconUrl,
                    transform: measureNativeArtwork(event.currentTarget),
                  })
              : undefined
          }
          className={cn(
            'size-full',
            isNative ? 'object-cover' : cn('object-contain', dims.iconPad)
          )}
          onError={() => setFailedIconUrl(iconUrl)}
        />
      ) : (
        monogram
      )}
    </span>
  )
}
