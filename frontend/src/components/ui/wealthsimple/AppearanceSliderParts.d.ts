import type { ReactElement } from 'react'

export function AppearanceLinearSlider(props: {
  value: number
  onChange: (value: number) => void
  label: string
  id?: string
  valueText?: string
  background?: string
  showTicks?: boolean
  min?: number
  max?: number
  step?: number
  scheme?: 'light' | 'dark'
}): ReactElement
