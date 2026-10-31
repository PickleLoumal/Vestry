import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { memo, type ComponentProps } from 'react'
import { NAVIGATION_ICON_MIGRATION } from './navigationIconMigration'
import { VestryIcon } from './VestryIcon'
import type { VestryIconName } from './vestryIconCatalog'
import { systemIconArtwork, systemIconStrokeWidth } from './systemIconWeight'

export type NavigationIconSource = IconSvgElement | VestryIconName

type Props = Omit<ComponentProps<typeof HugeiconsIcon>, 'icon' | 'ref'> & {
  icon: NavigationIconSource
  classicIcon?: IconSvgElement
  inheritColor?: boolean
  weight?: 'regular' | 'light'
}

/** Temporary boundary for gradual navigation migration; unmapped symbols retain Hugeicons. */
export const NavigationIcon = memo(function NavigationIcon({ icon, classicIcon, inheritColor = false, weight = 'regular', size = 24, className, style, strokeWidth, ...props }: Props) {
  const weightScale = weight === 'light' ? 0.8 : 1
  const name = typeof icon === 'string' ? icon : NAVIGATION_ICON_MIGRATION.get(icon)
  if (!name)
    return (
      <HugeiconsIcon
        icon={systemIconArtwork(icon as IconSvgElement, weightScale)}
        size={size}
        className={className}
        style={style}
        strokeWidth={strokeWidth === undefined && weight === 'regular' ? undefined : systemIconStrokeWidth(Number(strokeWidth ?? 1.7) * weightScale)}
        {...props}
      />
    )
  const scale = ['ui_sidebar_expand', 'ui_sidebar_collapse', 'ui_back', 'ui_forward'].includes(name)
    ? 1
    : name === 'pencil' ? 1.5 : 1.2
  return (
    <VestryIcon
      name={name}
      inheritColor={inheritColor}
      weightScale={weightScale}
      size={size}
      mode="multicolor"
      className={className}
      // Optical sizing changes artwork only; titlebar controls retain their native size.
      opticalVariant="navigation"
      classicIcon={classicIcon ?? (typeof icon === 'string' ? undefined : icon)}
      style={{ scale, ...style }}
    />
  )
})
