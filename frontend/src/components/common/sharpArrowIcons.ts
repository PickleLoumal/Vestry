import type { IconSvgElement } from '@hugeicons/react'

/**
 * Sharp-cornered drop-in replacements for the rounded hugeicons arrow set.
 * Same export names and 24x24 geometry, but straight lines with miter joins
 * so chevrons and arrowheads render with pointed corners.
 */

const stroke = {
  stroke: 'currentColor',
  strokeLinecap: 'butt',
  strokeLinejoin: 'miter',
  strokeWidth: '1.5',
} as const

function path(d: string, key: string): ['path', Record<string, string>] {
  return ['path', { d, ...stroke, key }]
}

export const ArrowRight01Icon: IconSvgElement = [path('M9 6L15 12L9 18', '0')]

export const ArrowLeft01Icon: IconSvgElement = [path('M15 6L9 12L15 18', '0')]

export const ArrowDown01Icon: IconSvgElement = [path('M6 9L12 15L18 9', '0')]

export const ArrowUp01Icon: IconSvgElement = [path('M6 15L12 9L18 15', '0')]

export const ArrowDown02Icon: IconSvgElement = [
  path('M12 5V19', '0'),
  path('M6 13L12 19L18 13', '1'),
]

export const ArrowUp02Icon: IconSvgElement = [path('M12 19V5', '0'), path('M6 11L12 5L18 11', '1')]

export const ArrowDownIcon: IconSvgElement = ArrowDown01Icon

export const ArrowUpIcon: IconSvgElement = ArrowUp01Icon

export const ArrowUpRight01Icon: IconSvgElement = [
  path('M8 7H17V16', '0'),
  path('M17 7L7 17', '1'),
]

export const ArrowDownLeft01Icon: IconSvgElement = [
  path('M7 8V17H16', '0'),
  path('M17 7L7 17', '1'),
]

export const ArrowLeftRightIcon: IconSvgElement = [
  path('M20 7H4', '0'),
  path('M7 4L4 7L7 10', '1'),
  path('M4 17H20', '2'),
  path('M17 14L20 17L17 20', '3'),
]

export const ArrowReloadHorizontalIcon: IconSvgElement = [
  path('M20.5 5.5H9.5C5.78672 5.5 3 8.18503 3 12', '0'),
  path('M3.5 18.5H14.5C18.2133 18.5 21 15.815 21 12', '1'),
  path('M18.5 3L21 5.5L18.5 8', '2'),
  path('M5.5 16L3 18.5L5.5 21', '3'),
]
