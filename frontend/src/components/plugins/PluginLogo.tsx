import '@/components/ui/button-surface.css'
import '@/components/subscriptions/subscription-brand.css'

const SIZE_CLASS = {
  large: 'size-[60px]',
  small: 'size-10',
  mention: 'size-4',
  inline: 'size-5',
} as const

export function PluginLogo({
  plugin,
  size = 'large',
  decorative = false,
}: {
  plugin: { logo: string; name: string }
  size?: keyof typeof SIZE_CLASS
  decorative?: boolean
}) {
  return (
    <span
      aria-hidden={decorative || undefined}
      className={`vestry-fluid-label subscription-glass-brand relative flex shrink-0 items-center justify-center overflow-hidden rounded-[33.333%] bg-transparent ${SIZE_CLASS[size]}`}
    >
      <img
        alt={decorative ? '' : `${plugin.name} plugin icon`}
        className="h-full w-full object-contain"
        src={plugin.logo}
      />
    </span>
  )
}
