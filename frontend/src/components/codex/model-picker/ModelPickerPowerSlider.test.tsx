import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { expect, it, vi } from 'vitest'
import { ModelPickerPowerSlider } from './ModelPickerPowerSlider'

function ControlledSlider() {
  const [index, setIndex] = useState(1)
  return (
    <ModelPickerPowerSlider
      selectedIndex={index}
      optionCount={3}
      onSelect={setIndex}
      ariaLabel="Effort"
      valueText={['Low', 'High', 'Max'][index]}
    />
  )
}

it('animates the thumb and fill together instead of jumping to the selected step', async () => {
  const { container } = render(<ControlledSlider />)
  const thumb = container.querySelector<HTMLElement>('._ThumbScale_3jngk_343')!
  const fill = container.querySelector<HTMLElement>('._Range_3jngk_226')!
  const initialLeft = thumb.style.left
  const initialFill = fill.style.transform
  fireEvent.keyDown(screen.getByRole('slider'), { key: 'ArrowLeft' })
  expect(screen.getByRole('slider')).toHaveAttribute('aria-valuetext', 'Low')
  expect(thumb.style.left).toBe(initialLeft)
  expect(fill.style.transform).toBe(initialFill)
  await waitFor(
    () => {
      const percent = Number(thumb.style.left.match(/calc\(([-\d.]+)%/)?.[1])
      expect(percent).toBeGreaterThan(0)
      expect(percent).toBeLessThan(50)
      expect(fill.style.transform).not.toBe(initialFill)
    },
    { interval: 10 }
  )
  await waitFor(() => expect(thumb.style.left).toBe('calc(0% + 13px)'))
  expect(fill.style.transform).toBe('translateX(calc(-100% + 0px))')
})

it('keeps the max effects mounted during their exit transition', async () => {
  const { container } = render(<ControlledSlider />)
  fireEvent.keyDown(screen.getByRole('slider'), { key: 'ArrowRight' })
  const max = container.querySelector<HTMLElement>('._MaxEffects_3jngk_236')!
  await waitFor(() => expect(Number(max.style.opacity)).toBe(1))
  fireEvent.keyDown(screen.getByRole('slider'), { key: 'ArrowLeft' })
  expect(max).toBeInTheDocument()
  await waitFor(() => expect(max).not.toBeInTheDocument())
})

it('does not change disabled effort from keyboard or wheel input', () => {
  const onSelect = vi.fn()
  const { container } = render(
    <ModelPickerPowerSlider
      selectedIndex={1}
      optionCount={3}
      onSelect={onSelect}
      ariaLabel="Effort"
      valueText="High"
      disabled
    />
  )
  fireEvent.keyDown(screen.getByRole('slider'), { key: 'ArrowRight' })
  fireEvent.wheel(container.querySelector('._Root_3jngk_19')!, { deltaY: -100 })
  expect(onSelect).not.toHaveBeenCalled()
})
