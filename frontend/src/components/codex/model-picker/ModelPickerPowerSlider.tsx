import { useReducedMotion } from 'motion/react'
import { useMemo, useState } from 'react'
import { ModelPickerPowerSliderImpl } from './ModelPickerPowerSliderImpl'
import { PowerSliderLabelContext } from './runtime-bridge'
import './model-picker-power-slider.css'

export function ModelPickerPowerSlider({
  selectedIndex,
  onSelect,
  optionCount,
  ariaLabel,
  valueText,
  disabled = false,
}: {
  selectedIndex: number
  onSelect: (index: number) => void
  optionCount: number
  ariaLabel: string
  valueText: string
  disabled?: boolean
}) {
  const reducedMotion = Boolean(useReducedMotion())
  const [keyboardFocused, setKeyboardFocused] = useState(false)
  const options = useMemo(
    () =>
      Array.from({ length: optionCount }, (_, index) => ({
        id: String(index),
        isMax: index === optionCount - 1,
      })),
    [optionCount]
  )
  return (
    <PowerSliderLabelContext.Provider value={{ label: ariaLabel, valueText }}>
      <div
        onFocusCapture={(event) => setKeyboardFocused(event.target.matches(':focus-visible'))}
        onBlurCapture={() => setKeyboardFocused(false)}
      >
        <ModelPickerPowerSliderImpl
          active
          disabled={disabled}
          fastModeEnabled={false}
          keyboardControlFocused={keyboardFocused}
          onDragToMax={() => {}}
          onSelectOption={(option) => onSelect(Number(option.id))}
          options={options}
          selectedOptionId={String(selectedIndex)}
          shouldReduceMotion={reducedMotion}
          transitionsReady
        />
      </div>
    </PowerSliderLabelContext.Provider>
  )
}
