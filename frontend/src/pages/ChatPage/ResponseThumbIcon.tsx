import { VestryIcon } from '@/components/icons/VestryIcon'
import { useIconStyle } from '@/components/icons/iconStylePreference'

/** Shared feedback artwork retains the existing active state and animation owners. */
export function ResponseThumbIcon({
  direction,
  active,
}: {
  direction: 'up' | 'down'
  active: boolean
}) {
  const iconStyle = useIconStyle()
  if (iconStyle === 'vestry') {
    return (
      <VestryIcon
        name={direction === 'up' ? 'ui_thumb_up' : 'ui_thumb_down'}
        size={16}
        className={active ? '[&_[data-role=primary]]:fill-current' : undefined}
        aria-hidden
      />
    )
  }
  return (
    <svg
      width={16}
      height={16}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <g transform={direction === 'down' ? 'rotate(180 12 12)' : undefined}>
        <path
          d="M8 10.4C10 8.8 11.3 6.3 11.8 3.8C11.9 3.1 12.5 2.7 13.2 2.9C14.6 3.3 15.2 4.9 14.8 6.5L14.2 9H18.2C20.1 9 21.1 10.3 20.7 12.2L19.5 17.9C19.2 19.4 18.1 20.2 16.6 20.2H11.6C10.1 20.2 9.2 19.8 8 18.9Z"
          fill={active ? 'currentColor' : 'none'}
        />
        <rect x={3} y={9.7} width={4.8} height={10.8} rx={1.8} />
      </g>
    </svg>
  )
}
