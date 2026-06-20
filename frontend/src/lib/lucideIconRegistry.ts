import type { LucideIcon } from 'lucide-react'
import * as Lucide from 'lucide-react'

const EXCLUDE = new Set([
  'Icon',
  'IconNode',
  'LucideIcon',
  'LucideProps',
  'createLucideIcon',
])

function isPickerIcon(name: string): boolean {
  if (!/^[A-Z]/.test(name) || EXCLUDE.has(name)) {
    return false
  }
  if (name.endsWith('Icon')) {
    const base = name.slice(0, -4)
    if (base in Lucide) {
      return false
    }
  }
  const v = (Lucide as Record<string, unknown>)[name]
  return typeof v === 'function' || (typeof v === 'object' && v !== null)
}

/** Sorted Lucide React export names (PascalCase) for icon pickers — mirrors [lucide.dev/icons](https://lucide.dev/icons/). */
export const LUCIDE_PICKER_ICON_NAMES: string[] = Object.keys(Lucide)
  .filter(isPickerIcon)
  .sort((a, b) => a.localeCompare(b))

export function getLucideIconByName(name: string): LucideIcon | null {
  if (!name || !/^[A-Z][a-zA-Z0-9]*$/.test(name)) {
    return null
  }
  const Icon = (Lucide as unknown as Record<string, LucideIcon | undefined>)[name]
  return Icon ?? null
}
