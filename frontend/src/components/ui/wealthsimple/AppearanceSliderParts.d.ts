import type { ReactElement } from 'react'

export function AppearanceLinearSlider(props: {
  value: number
  onChange: (value: number) => void
  label: string
  id?: string
  valueText?: string
  background?: string
  /** Full-width gradient stops in six-digit hex, also sampled by the glass thumb. */
  trackColors?: readonly string[]
  /** Keep the transparent glass finish at rest while retaining press geometry. */
  glassAtRest?: boolean
  disabled?: boolean
  showTicks?: boolean
  min?: number
  max?: number
  step?: number
  scheme?: 'light' | 'dark'
}): ReactElement

export function AppearanceStepSlider(props: {
  value: number
  onChange: (value: number) => void
  steps?: number
  includeEndpoints?: boolean
  valueText?: string
  label: string
  scheme?: 'light' | 'dark'
}): ReactElement
