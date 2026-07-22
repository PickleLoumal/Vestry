import amexLogoUrl from '@/assets/cards/amex-logo.svg'
import jcbLogoUrl from '@/assets/cards/jcb-emblem-color.png'
import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import unionpayLogoUrl from '@/assets/cards/unionpay-logo.svg'
import unionpayMonochromeLogoUrl from '@/assets/cards/unionpay-monochrome-logo.png'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'
import type { CardNetwork } from './cardNetwork'

type CardNetworkLogoSurface = 'light' | 'dark'
type CardNetworkLogoTone = 'brand' | 'silver'

interface CardNetworkLogoProps {
  network: CardNetwork
  surface?: CardNetworkLogoSurface
  tone?: CardNetworkLogoTone
  className?: string
  /** Target height of the non-transparent artwork, independent of source-canvas whitespace. */
  paintedHeight?: number
}

export type CardNetworkLogoGeometry = {
  canvas: CardNetworkLogoBounds
  paintedBounds: CardNetworkLogoBounds
}

export type CardNetworkLogoBounds = {
  x: number
  y: number
  width: number
  height: number
}

const BRAND_LOGO_GEOMETRY: Record<Exclude<CardNetwork, 'generic'>, CardNetworkLogoGeometry> = {
  visa: {
    canvas: { x: 720, y: 720, width: 1950, height: 650 },
    paintedBounds: { x: 732.26, y: 728.88, width: 1920.01, height: 620.08 },
  },
  mastercard: {
    canvas: { x: 0, y: 0, width: 152.4, height: 108 },
    paintedBounds: { x: 18, y: 18, width: 116.4, height: 72 },
  },
  amex: {
    canvas: { x: 0, y: 0, width: 70, height: 70 },
    paintedBounds: { x: 5.7, y: 16.3, width: 58.6, height: 37.5 },
  },
  unionpay: {
    canvas: { x: 0, y: 0, width: 256, height: 160 },
    paintedBounds: {
      x: 0,
      y: 0.000667563305,
      width: 256,
      height: 159.838973436695,
    },
  },
  jcb: {
    canvas: { x: 0, y: 0, width: 1183, height: 888 },
    paintedBounds: { x: 0, y: 0, width: 1183, height: 888 },
  },
}

const UNIONPAY_SILVER_GEOMETRY: CardNetworkLogoGeometry = {
  canvas: { x: 0, y: 0, width: 1385, height: 930 },
  paintedBounds: { x: 53, y: 53, width: 1272, height: 824 },
}

const NORMALIZED_LOGO_HORIZONTAL_BLEED: Partial<
  Record<Exclude<CardNetwork, 'generic'>, { start: number; end: number }>
> = {
  mastercard: { start: 0.5, end: 0.5 },
}

const NORMALIZED_LOGO_VERTICAL_BLEED: Partial<
  Record<Exclude<CardNetwork, 'generic'>, { top: number; bottom: number }>
> = {
  mastercard: { top: 0.5, bottom: 0.5 },
}

export function getCardNetworkLogoGeometry(
  network: CardNetwork,
  tone: CardNetworkLogoTone = 'brand'
): CardNetworkLogoGeometry | null {
  if (network === 'generic') return null
  if (network === 'unionpay' && tone === 'silver') return UNIONPAY_SILVER_GEOMETRY
  return BRAND_LOGO_GEOMETRY[network]
}

function normalizedLogoFrame({
  image,
  network,
  tone,
  paintedHeight,
  className,
}: {
  image: ReactNode
  network: Exclude<CardNetwork, 'generic'>
  tone: CardNetworkLogoTone
  paintedHeight: number
  className?: string
}) {
  const geometry = getCardNetworkLogoGeometry(network, tone)
  if (!geometry) return image

  const scale = paintedHeight / geometry.paintedBounds.height
  const canvasWidth = geometry.canvas.width * scale
  const canvasHeight = geometry.canvas.height * scale
  const paintedWidth = geometry.paintedBounds.width * scale
  const horizontalBleed = NORMALIZED_LOGO_HORIZONTAL_BLEED[network] ?? { start: 0, end: 0 }
  const verticalBleed = NORMALIZED_LOGO_VERTICAL_BLEED[network] ?? { top: 0, bottom: 0 }
  const imageLeft = horizontalBleed.start - (geometry.paintedBounds.x - geometry.canvas.x) * scale
  const imageTop = verticalBleed.top - (geometry.paintedBounds.y - geometry.canvas.y) * scale

  return (
    <span
      data-card-network-frame={network}
      className={cn('relative inline-block shrink-0 overflow-hidden align-middle', className)}
      style={{
        width: paintedWidth + horizontalBleed.start + horizontalBleed.end,
        height: paintedHeight + verticalBleed.top + verticalBleed.bottom,
      }}
      aria-hidden
    >
      <span
        className="absolute inline-flex max-w-none"
        style={{ left: imageLeft, top: imageTop, width: canvasWidth, height: canvasHeight }}
      >
        {image}
      </span>
    </span>
  )
}

type CardNetworkLogoPresentation = {
  src: string
  defaultHeightClassName: string
  opacityClassName: string
  invertOnDark: boolean
}

function getCardNetworkLogoPresentation(
  network: Exclude<CardNetwork, 'generic'>,
  tone: CardNetworkLogoTone
): CardNetworkLogoPresentation {
  switch (network) {
    case 'visa':
      return {
        src: visaLogoUrl,
        defaultHeightClassName: 'h-4',
        opacityClassName: 'opacity-90',
        invertOnDark: true,
      }
    case 'mastercard':
      return {
        src: mastercardSymbolUrl,
        defaultHeightClassName: 'h-7',
        opacityClassName: 'opacity-90',
        invertOnDark: false,
      }
    case 'amex':
      return {
        src: amexLogoUrl,
        defaultHeightClassName: 'h-7',
        opacityClassName: 'opacity-90',
        invertOnDark: true,
      }
    case 'unionpay':
      return {
        src: tone === 'silver' ? unionpayMonochromeLogoUrl : unionpayLogoUrl,
        defaultHeightClassName: 'h-7',
        opacityClassName: tone === 'silver' ? 'opacity-90' : 'opacity-95',
        invertOnDark: false,
      }
    case 'jcb':
      return {
        src: jcbLogoUrl,
        defaultHeightClassName: 'h-7',
        opacityClassName: 'opacity-90',
        invertOnDark: false,
      }
  }
}

export function CardNetworkLogo({
  network,
  surface = 'light',
  tone = 'brand',
  className,
  paintedHeight,
}: CardNetworkLogoProps) {
  if (network === 'generic') return null

  const presentation = getCardNetworkLogoPresentation(network, tone)
  const image = (
    <img
      src={presentation.src}
      alt=""
      draggable={false}
      aria-hidden
      data-card-network={network}
      data-card-logo-tone={network === 'unionpay' ? tone : undefined}
      className={cn(
        'w-auto select-none',
        presentation.opacityClassName,
        surface === 'dark' && presentation.invertOnDark && 'brightness-0 invert',
        paintedHeight === undefined
          ? (className ?? presentation.defaultHeightClassName)
          : 'h-full max-w-none'
      )}
    />
  )

  return paintedHeight === undefined
    ? image
    : normalizedLogoFrame({ image, network, tone, paintedHeight, className })
}
