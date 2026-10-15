import { AppleIcon } from '@hugeicons/core-free-icons'
import type { IconSvgElement } from '@hugeicons/react'

/** Filled Apple silhouette shared by Mobile navigation and its page header. */
export const AppleLogoIcon: IconSvgElement = AppleIcon.map(([tag, attributes]) => [
  tag,
  { ...attributes, fill: 'currentColor', stroke: 'none' },
])
