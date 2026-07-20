import { FilterMailIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'

/**
 * FilterMail three-bar empty art: middle bar stays dark; top + bottom are light gray.
 * Hugeicons only tints paths that carry `opacity` as secondaryColor.
 */
const EmptyFilterIcon = [
  [
    FilterMailIcon[0][0],
    {
      ...FilterMailIcon[0][1],
      opacity: 1,
    },
  ],
  FilterMailIcon[1],
  [
    FilterMailIcon[2][0],
    {
      ...FilterMailIcon[2][1],
      opacity: 1,
    },
  ],
] as IconSvgElement

export function EmptyFilterIllustration({ className }: { className?: string }) {
  return (
    <HugeiconsIcon
      icon={EmptyFilterIcon}
      size={20}
      strokeWidth={1.6}
      primaryColor="#3F3F46"
      secondaryColor="#D4D4D8"
      disableSecondaryOpacity
      className={className}
      aria-hidden
    />
  )
}
