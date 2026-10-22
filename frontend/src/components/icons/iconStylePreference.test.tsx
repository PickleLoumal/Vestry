import { act, render } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { VestryIcon } from './VestryIcon'
import { NavigationIcon } from './NavigationIcon'
import { CategoryIconPreview } from '@/features/categories/categoryIcons'
import { setIconStyle, ICON_STYLE_STORAGE_KEY } from './iconStylePreference'
import { Calendar03Icon } from '@hugeicons/core-free-icons'

afterEach(() => { act(() => setIconStyle('vestry')) })

it('switches all mounted owners immediately and retains the saved category choice', () => {
  const { container } = render(<>
    <NavigationIcon icon={Calendar03Icon} size={16} />
    <VestryIcon name="wallet_horizontal_unified_stroke" />
    <CategoryIconPreview iconKey="vestry:food_apple" name="餐饮" />
    <VestryIcon name="housing" respectPreference={false} />
  </>)
  expect(container.querySelector('[data-vestry-icon="food_apple"]')).not.toBeNull()
  act(() => setIconStyle('classic'))
  expect(localStorage.getItem(ICON_STYLE_STORAGE_KEY)).toBe('classic')
  expect(container.querySelector('[data-classic-icon="subscriptions"]')).not.toBeNull()
  expect(container.querySelector('[data-classic-icon="wallet_horizontal_unified_stroke"]')).not.toBeNull()
  expect(container.querySelector('[data-classic-category-icon]')).not.toBeNull()
  expect(container.querySelector('[data-vestry-icon="housing"]')).not.toBeNull()
  act(() => setIconStyle('vestry'))
  expect(container.querySelector('[data-vestry-icon="food_apple"]')).not.toBeNull()
  expect(container.querySelector('[data-classic-icon]')).toBeNull()
})

it('restores persisted choice and follows other-window storage changes', () => {
  localStorage.setItem(ICON_STYLE_STORAGE_KEY, 'classic')
  const { container } = render(<VestryIcon name="calendar" />)
  expect(container.querySelector('[data-classic-icon]')).not.toBeNull()
  act(() => {
    localStorage.setItem(ICON_STYLE_STORAGE_KEY, 'vestry')
    window.dispatchEvent(new StorageEvent('storage', { key: ICON_STYLE_STORAGE_KEY }))
  })
  expect(container.querySelector('[data-vestry-icon]')).not.toBeNull()
})
