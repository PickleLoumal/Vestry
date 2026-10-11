import * as Slider from '@radix-ui/react-slider'
import {
  AnimatePresence,
  animate,
  motion,
  useMotionValue,
  useReducedMotion,
  useTransform,
} from 'motion/react'
import * as React from 'react'
import * as compilerRuntime from 'react/compiler-runtime'
import * as jsxRuntime from 'react/jsx-runtime'

export const PowerSliderLabelContext = React.createContext({ label: 'Power', valueText: '' })

const AccessibleThumb = React.forwardRef<
  React.ElementRef<typeof Slider.Thumb>,
  React.ComponentPropsWithoutRef<typeof Slider.Thumb>
>((props, ref) => {
  const { label, valueText } = React.useContext(PowerSliderLabelContext)
  return (
    <Slider.Thumb
      {...props}
      ref={ref}
      aria-hidden={undefined}
      aria-label={label}
      aria-valuetext={valueText}
      tabIndex={0}
    />
  )
})
AccessibleThumb.displayName = 'CodexPowerSliderThumb'

export const s = () => React
export const u = () => jsxRuntime
export const d = () => compilerRuntime
export const l = () => undefined
export const f = () => undefined
export {
  useTransform as n,
  animate as r,
  useReducedMotion as i,
  motion as a,
  useMotionValue as o,
  AnimatePresence as c,
  AccessibleThumb as p,
}
export const ee = Slider.Track
export const te = Slider.Root
