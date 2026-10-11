import type { ReactElement } from 'react'
export interface PowerOption { id: string; isMax: boolean }
export function ModelPickerPowerSliderImpl(props: {
  active: boolean
  disabled?: boolean
  fastModeEnabled: boolean
  keyboardControlFocused: boolean
  onDragToMax: () => void
  onSelectOption: (option: PowerOption) => void
  options: PowerOption[]
  selectedOptionId: string
  shouldReduceMotion?: boolean
  transitionsReady?: boolean
}): ReactElement | null
