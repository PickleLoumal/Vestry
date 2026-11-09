import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { CLASSIC_ICON_REGISTRY } from './classicIconRegistry'
import { useIconStyle } from './iconStylePreference'
import { useTheme } from 'next-themes'
import { createElement, forwardRef, memo, useId, type SVGProps, type ReactNode } from 'react'
import { useIconAppearance, supportsSingleIconColor, type IconAppearance, type IconRole } from './iconAppearance'
import data from './vestryInlineData.json'
import { themedIconAppearance } from './iconThemeColors'
import opticalOffsets from './vestryOpticalOffsets.json'
import type { VestryIconMode, VestryIconName } from './vestryIconCatalog'
import { SYSTEM_ICON_STROKE_SCALE, systemIconStrokeWidth } from './systemIconWeight'

export interface VestryIconProps extends Omit<SVGProps<SVGSVGElement>, 'name'> {
  name: VestryIconName
  usage?: 'interface' | 'category'
  size?: number | string
  mode?: VestryIconMode
  appearance?: 'light' | 'dark'
  label?: string
  opticalVariant?: 'navigation'
  classicIcon?: IconSvgElement
  classicSize?: number | string
  monochromeColor?: string
  inheritColor?: boolean
  weightScale?: number
  respectPreference?: boolean
  previewAppearance?: IconAppearance
}

type NodeData = [string, Record<string, unknown>, number[]]
const nodes = data.nodes as NodeData[]
const icons: Record<string, number> = data.icons
// Audited translation only: preserve authored sizes, strokes and composition.
const opticalTranslations: Partial<Record<VestryIconName, number[]>> = opticalOffsets

const gradientRoles = new Map<number, Map<string, IconRole>>()
function rolesFor(root: number) {
  const cached = gradientRoles.get(root)
  if (cached) return cached
  const roles = new Map<string, IconRole>()
  function visit(index: number) {
    const [tag, attrs, children] = nodes[index]
    if (tag === 'mask') return
    const role = attrs['data-role'] as IconRole | undefined
    if (role)
      for (const paint of [attrs.fill, attrs.stroke]) {
        const id = typeof paint === 'string' ? paint.match(/url\(#([^)]+)\)/)?.[1] : undefined
        if (id) roles.set(id, role)
      }
    children.forEach(visit)
  }
  visit(root)
  gradientRoles.set(root, roles)
  return roles
}

function renderNode(
  index: number,
  prefix: string,
  monochrome: boolean,
  key: number,
  inMask = false,
  config?: IconAppearance,
  roles?: Map<string, IconRole>,
  gradientColors?: [string, string],
  strokeScale = 1
): ReactNode {
  const [tag, attributes, children] = nodes[index]
  const masked = inMask || tag === 'mask'
  const props: Record<string, unknown> = { ...attributes, key }
  if (props.strokeWidth !== undefined && strokeScale !== 1) {
    props.strokeWidth = Number((Number(props.strokeWidth) * strokeScale).toFixed(4))
  }
  let colors = gradientColors
  if (!masked && tag === 'linearGradient' && config) {
    const role =
      config.mode === 'monochrome' || config.mode === 'hierarchical'
        ? 'primary'
        : (roles?.get(String(attributes.id)) ?? 'primary')
    colors = config.customColors
      ? config.colors[role]
      : [
          String(nodes[children[0]][1].stopColor),
          String(nodes[children[children.length - 1]][1].stopColor),
        ]
    if (config.paint === 'solid') colors = [colors[0], colors[0]]
    // Rotate in the authored coordinate space, including userSpaceOnUse gradients.
    const x1 = Number(attributes.x1)
    const y1 = Number(attributes.y1)
    const x2 = Number(attributes.x2)
    const y2 = Number(attributes.y2)
    const radius = Math.hypot(x2 - x1, y2 - y1) / 2
    const angle = (config.angle * Math.PI) / 180
    Object.assign(props, {
      x1: (x1 + x2) / 2 - Math.cos(angle) * radius,
      y1: (y1 + y2) / 2 - Math.sin(angle) * radius,
      x2: (x1 + x2) / 2 + Math.cos(angle) * radius,
      y2: (y1 + y2) / 2 + Math.sin(angle) * radius,
    })
  }
  if (!masked && tag === 'stop' && colors)
    props.stopColor = colors[Number(attributes.offset) >= 0.5 ? 1 : 0]
  for (const [name, value] of Object.entries(props)) {
    if (typeof value !== 'string') continue
    if (name === 'id') props[name] = prefix + value
    else if (monochrome && (name === 'stroke' || name === 'fill') && value !== 'none' && !masked) {
      // Preserve mask luminance while letting monochrome artwork inherit color.
      props[name] = 'currentColor'
    } else if (value.includes('url(#'))
      props[name] = value.replace(/url\(#([^)]+)\)/g, `url(#${prefix}$1)`)
  }
  return createElement(
    tag,
    props,
    ...children.map((child, i) =>
      renderNode(child, prefix, monochrome, i, masked, config, roles, colors, strokeScale)
    )
  )
}

/** Actual inline SVG nodes, with instance-local gradient, mask and clip IDs. */
export const VestryIcon = memo(forwardRef<SVGSVGElement, VestryIconProps>(function VestryIcon(
  {
    name,
    usage = 'interface',
    size = 24,
    mode = 'multicolor',
    appearance,
    label,
    opticalVariant,
    classicIcon,
    classicSize,
    respectPreference = true,
    inheritColor = false,
    weightScale = 1,
    monochromeColor,
    previewAppearance,
    style,
    children,
    ...props
  },
  ref
) {
  const iconStyle = useIconStyle()
  const savedAppearance = useIconAppearance(usage === 'category')
  const interfaceIcon = usage === 'interface'
  let config = interfaceIcon || inheritColor ? undefined :
    previewAppearance ??
    (respectPreference
      ? (savedAppearance.overrides[name] ?? savedAppearance.defaults ?? undefined)
      : undefined)
  mode = interfaceIcon || inheritColor ? 'monochrome' : config?.mode ?? mode
  const categoryMonochrome = supportsSingleIconColor(mode) && !interfaceIcon && Boolean(monochromeColor)
  if (categoryMonochrome) config = undefined
  const { resolvedTheme } = useTheme()
  const prefix = `vestry-${useId()}-`
  const legacyIcon = classicIcon ?? CLASSIC_ICON_REGISTRY.get(name)
  if (respectPreference && iconStyle === 'classic' && legacyIcon) {
    return (
      <HugeiconsIcon
        ref={ref}
        icon={legacyIcon}
        size={classicSize ?? size}
        strokeWidth={(interfaceIcon ? systemIconStrokeWidth(1.7) : 1.7) * weightScale}
        className={props.className}
        style={{ ...style, ...(!interfaceIcon && monochromeColor ? { color: monochromeColor } : {}), scale: 1 }}
        role={label ? 'img' : undefined}
        aria-label={label}
        aria-hidden={label ? undefined : true}
        data-classic-icon={name}
      />
    )
  }
  const theme = appearance ?? (resolvedTheme === 'dark' ? 'dark' : 'light')
  if (config) config = themedIconAppearance(config, theme)
  const variant = `${mode}/${theme}/${name}`
  // The pencil needs 1.5x optical sizing; compensate its stroke in every mode,
  // including mask geometry, rather than only the multicolor asset.
  const opticalStrokeScale = opticalVariant === 'navigation' && name === 'pencil' ? 1.2 / 1.5 : 1
  // The four-module drawing fills more of its canvas than neighboring navigation
  // symbols. Match their painted bounds (~13–14px) without thinning its strokes.
  const artworkScale = opticalVariant === 'navigation' && name === 'ui_plugins' ? 0.9 : 1
  const strokeScale = opticalStrokeScale * (interfaceIcon ? SYSTEM_ICON_STROKE_SCALE : 1) * weightScale / artworkScale
  const translation = opticalTranslations[name]
  const artworkTransform = [
    translation ? `translate(${translation[0]} ${translation[1]})` : '',
    artworkScale !== 1 ? `translate(12 12) scale(${artworkScale}) translate(-12 -12)` : '',
  ].filter(Boolean).join(' ') || undefined
  // Runtime callers and hot reload can briefly reference an unavailable symbol.
  // Keep the page usable while retaining the requested ID in data-vestry-icon.
  const rootIndex = icons[variant] ?? icons[`multicolor/${theme}/other`]
  const [, rootProps, childNodes] = nodes[rootIndex]
  return (
    <svg
      {...rootProps}
      {...props}
      ref={ref}
      width={size}
      height={size}
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      data-vestry-icon={name}
      data-vestry-usage={usage}
      data-vestry-mode={mode}
      data-vestry-appearance={theme}
      // SVG dimensions are defaults; class and container CSS must remain able to size icons.
      style={{ display: 'block', flexShrink: 0, ...style, ...(categoryMonochrome ? { color: monochromeColor } : {}) }}
    >
      <g transform={artworkTransform}>
        {childNodes.map((child, i) =>
          renderNode(
            child,
            prefix,
            (mode === 'monochrome' && !config) || categoryMonochrome,
            i,
            false,
            config,
            rolesFor(rootIndex),
            undefined,
            strokeScale
          )
        )}
      </g>
      {children}
    </svg>
  )
}))
