import type { ReactNode } from 'react'

// ── Weather icons (thin-stroke SVG, inherits currentColor) ────────────────

const s = 13 // icon size

const SunIcon = () => (
  <svg
    width={s}
    height={s}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
  </svg>
)

const CloudIcon = () => (
  <svg
    width={s}
    height={s}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z" />
  </svg>
)

const PartlyCloudyIcon = () => (
  <svg
    width={s}
    height={s}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <path d="M12.8 3a6 6 0 0 0-1.6 11.2" />
    <path d="M17 6.1A6 6 0 0 1 18 6a4 4 0 0 1 0 8h-8a5 5 0 0 1-.8-9.9" />
    <path d="M6 2v2M2 6h2M18.4 2.6l-1.4 1.4" />
  </svg>
)

const RainIcon = () => (
  <svg
    width={s}
    height={s}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <path d="M17.5 17H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z" />
    <path d="M11 20v2M7 20v2M15 20v2" />
  </svg>
)

const SnowIcon = () => (
  <svg
    width={s}
    height={s}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <path d="M17.5 17H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z" />
    <path d="M11 20h.01M7 20h.01M15 20h.01M11 23h.01M7 23h.01M15 23h.01" />
  </svg>
)

const FogIcon = () => (
  <svg
    width={s}
    height={s}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <path d="M17.5 15H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z" />
    <path d="M5 19h14M3 22h18" />
  </svg>
)

const ThunderIcon = () => (
  <svg
    width={s}
    height={s}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <path d="M17.5 17H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z" />
    <path d="M13 17l-2 5h3l-2 4" />
  </svg>
)

// ── Exported: weather code → icon ─────────────────────────────────────────

export function WeatherIcon({ code }: { code: string | null }): ReactNode {
  if (!code) return null
  const c = code.toLowerCase()
  if (c.includes('thunder')) return <ThunderIcon />
  if (c.includes('snow') || c.includes('grains')) return <SnowIcon />
  if (c.includes('rain') || c.includes('drizzle') || c.includes('shower')) return <RainIcon />
  if (c.includes('fog')) return <FogIcon />
  if (c.includes('partly')) return <PartlyCloudyIcon />
  if (c.includes('overcast') || c.includes('cloudy')) return <CloudIcon />
  return <SunIcon />
}
