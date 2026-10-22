import { useSyncExternalStore } from 'react'
import { VESTRY_ICON_CATALOG, type VestryIconMode, type VestryIconName } from './vestryIconCatalog'

/** Modes whose layers share one tint (opacity may vary). */
export function supportsSingleIconColor(mode: VestryIconMode) {
  return mode === 'automatic' || mode === 'monochrome' || mode === 'hierarchical'
}

export const ICON_GRADIENT_ANGLES = [0, 90, 270, 360] as const

export type IconRole = 'primary' | 'secondary' | 'tertiary'
export interface IconAppearance {
  mode: VestryIconMode
  paint: 'gradient' | 'solid'
  customColors: boolean
  colors: Record<IconRole, [string, string]>
  angle: number
}
export interface IconAppearanceDocument {
  defaults: IconAppearance | null
  overrides: Partial<Record<VestryIconName, IconAppearance>>
}
export const DEFAULT_ICON_APPEARANCE: IconAppearance = {
  mode: 'multicolor',
  paint: 'gradient',
  customColors: false,
  angle: 90,
  colors: {
    primary: ['#829690', '#5A706A'],
    secondary: ['#BC9D79', '#987751'],
    tertiary: ['#91A7B6', '#607B8C'],
  },
}
export const ICON_APPEARANCE_STORAGE_KEY = 'vestry_icon_appearance_v1'
const empty: IconAppearanceDocument = { defaults: null, overrides: {} }
const ids = new Set<string>(VESTRY_ICON_CATALOG.map((icon) => icon.id))
const modes = new Set(['automatic', 'monochrome', 'hierarchical', 'palette', 'multicolor'])
function parseAppearance(value: unknown): IconAppearance | null {
  if (!value || typeof value !== 'object') return null
  const v = value as IconAppearance
  if (
    !modes.has(v.mode) ||
    !['gradient', 'solid'].includes(v.paint) ||
    typeof v.customColors !== 'boolean' ||
    !Number.isFinite(v.angle) ||
    v.angle < 0 ||
    v.angle > 360
  )
    return null
  for (const role of ['primary', 'secondary', 'tertiary'] as const) {
    if (
      !Array.isArray(v.colors?.[role]) ||
      v.colors[role].length !== 2 ||
      !v.colors[role].every((color) => typeof color === 'string' && /^#[\da-f]{6}$/i.test(color))
    )
      return null
  }
  return {
    mode: v.mode,
    paint: v.paint,
    customColors: v.customColors,
    angle: ICON_GRADIENT_ANGLES.reduce<number>((nearest, angle) => Math.abs(angle - v.angle) < Math.abs(nearest - v.angle) ? angle : nearest, 0),
    colors: {
      primary: [...v.colors.primary],
      secondary: [...v.colors.secondary],
      tertiary: [...v.colors.tertiary],
    },
  }
}
export function parseIconAppearanceDocument(value: unknown): IconAppearanceDocument {
  if (!value || typeof value !== 'object') return empty
  const v = value as IconAppearanceDocument
  const overrides: IconAppearanceDocument['overrides'] = {}
  if (v.overrides && typeof v.overrides === 'object') {
    for (const [id, config] of Object.entries(v.overrides)) {
      const parsed = parseAppearance(config)
      if (ids.has(id) && parsed) overrides[id as VestryIconName] = parsed
    }
  }
  return { defaults: parseAppearance(v.defaults), overrides }
}
let raw: string | null | undefined
let cached = empty
let initialized = false
const listeners = new Set<() => void>()
function refresh() {
  initialized = true
  try {
    const next = localStorage.getItem(ICON_APPEARANCE_STORAGE_KEY)
    if (next !== raw) {
      raw = next
      try {
        cached = parseIconAppearanceDocument(next ? JSON.parse(next) : null)
      } catch {
        cached = empty
      }
    }
  } catch {
    /* Retain the last readable configuration. */
  }
  return cached
}
function snapshot() {
  if (!initialized) refresh()
  return cached
}
function storage(event: StorageEvent) {
  if (event.key === ICON_APPEARANCE_STORAGE_KEY || event.key === null) {
    refresh()
    listeners.forEach((notify) => notify())
  }
}
function subscribe(notify: () => void) {
  if (!listeners.size) {
    window.addEventListener('storage', storage)
    refresh()
  }
  listeners.add(notify)
  return () => {
    listeners.delete(notify)
    if (!listeners.size) {
      window.removeEventListener('storage', storage)
      initialized = false
    }
  }
}
const noSubscription = () => () => {}
const emptySnapshot = () => empty
export function useIconAppearance(enabled = true) {
  return useSyncExternalStore(enabled ? subscribe : noSubscription, enabled ? snapshot : emptySnapshot, emptySnapshot)
}
export function saveIconAppearance(document: IconAppearanceDocument) {
  const normalized = parseIconAppearanceDocument(document)
  // Failed persistence must not be reported as saved or applied.
  const serialized = JSON.stringify(normalized)
  localStorage.setItem(ICON_APPEARANCE_STORAGE_KEY, serialized)
  raw = serialized
  initialized = true
  cached = normalized
  listeners.forEach((notify) => notify())
}
export function effectiveIconAppearance(document: IconAppearanceDocument, name: VestryIconName) {
  return document.overrides[name] ?? document.defaults ?? DEFAULT_ICON_APPEARANCE
}
