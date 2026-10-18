import { cn } from '@/lib/utils'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { VestrySelectionMenuContent } from '@/components/ui/vestry-selection-menu'
import { AppearanceLinearSlider } from '@/components/ui/wealthsimple/AppearanceSliderParts.jsx'
import { Check, Pipette } from '@/components/icons/AppIcons'
import { type PointerEvent, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { CATEGORY_COLORS } from './categoryTree'
import './category-color-picker.css'

type Hsv = { h: number; s: number; v: number }
type EyeDropperConstructor = new () => {
  open: (options: { signal: AbortSignal }) => Promise<{ sRGBHex: string }>
}

const HUE_COLORS = ['#ff0000', '#ffff00', '#00ff00', '#00ffff', '#0000ff', '#ff00ff', '#ff0000']

function normalizeHex(value: string): string | null {
  const hex = value.trim().replace(/^#/, '')
  if (/^[\da-f]{3}$/i.test(hex)) {
    return `#${[...hex].map((digit) => digit + digit).join('')}`.toUpperCase()
  }
  return /^[\da-f]{6}$/i.test(hex) ? `#${hex.toUpperCase()}` : null
}

function hexToHsv(hex: string): Hsv {
  const normalized = normalizeHex(hex) ?? CATEGORY_COLORS[0]
  const [r, g, b] = [1, 3, 5].map((offset) => Number.parseInt(normalized.slice(offset, offset + 2), 16) / 255)
  const max = Math.max(r, g, b)
  const min = Math.min(r, g, b)
  const delta = max - min
  const hue = delta === 0 ? 0 : max === r
    ? ((g - b) / delta) % 6
    : max === g ? (b - r) / delta + 2 : (r - g) / delta + 4
  return { h: (hue * 60 + 360) % 360, s: max === 0 ? 0 : delta / max, v: max }
}

function hsvToHex({ h, s, v }: Hsv): string {
  const channel = (offset: number) => {
    const k = (offset + h / 60) % 6
    const value = v - v * s * Math.max(0, Math.min(k, 4 - k, 1))
    return Math.round(value * 255).toString(16).padStart(2, '0')
  }
  return `#${channel(5)}${channel(3)}${channel(1)}`.toUpperCase()
}

function CustomColorEditor({
  value,
  disabled,
  onApply,
  onPickingChange,
}: {
  value: string
  disabled: boolean
  onApply: (value: string) => void
  onPickingChange: (picking: boolean) => void
}) {
  const [hsv, setHsv] = useState(() => hexToHsv(value))
  const [hex, setHex] = useState(() => normalizeHex(value) ?? CATEGORY_COLORS[0])
  const fieldRef = useRef<HTMLDivElement>(null)
  const pickerRef = useRef<AbortController | null>(null)
  const EyeDropper = (window as Window & { EyeDropper?: EyeDropperConstructor }).EyeDropper
  const validHex = normalizeHex(hex)
  const preview = hsvToHex(hsv)

  useEffect(() => {
    fieldRef.current?.focus()
    return () => pickerRef.current?.abort()
  }, [])

  const pickColor = async () => {
    if (disabled || !EyeDropper || pickerRef.current) return
    const controller = new AbortController()
    pickerRef.current = controller
    onPickingChange(true)
    try {
      const result = await new EyeDropper().open({ signal: controller.signal })
      const color = normalizeHex(result.sRGBHex)
      if (color && !controller.signal.aborted) {
        setHex(color)
        setHsv(hexToHsv(color))
      }
    } catch (error) {
      if (!controller.signal.aborted && !(error instanceof DOMException && error.name === 'AbortError')) {
        toast.error('Unable to pick a color')
      }
    } finally {
      pickerRef.current = null
      onPickingChange(false)
    }
  }

  const update = (next: Hsv) => {
    setHsv(next)
    setHex(hsvToHex(next))
  }
  const updatePosition = (event: PointerEvent<HTMLDivElement>) => {
    const rect = event.currentTarget.getBoundingClientRect()
    if (!rect.width || !rect.height) return
    update({
      ...hsv,
      s: Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)),
      v: 1 - Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height)),
    })
  }

  return (
    <>
      <div
        ref={fieldRef}
        role="slider"
        tabIndex={disabled ? -1 : 0}
        aria-label="Saturation and brightness"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(hsv.s * 100)}
        aria-valuetext={`${Math.round(hsv.s * 100)}% saturation, ${Math.round(hsv.v * 100)}% brightness`}
        aria-disabled={disabled}
        className="category-color-field relative h-32 touch-none rounded-[10px] outline-none supports-[corner-shape:squircle]:rounded-[18px] supports-[corner-shape:squircle]:[corner-shape:squircle]"
        style={{ backgroundColor: `hsl(${hsv.h} 100% 50%)` }}
        onPointerDown={(event) => {
          if (disabled || event.button !== 0) return
          event.preventDefault()
          event.currentTarget.focus()
          event.currentTarget.setPointerCapture(event.pointerId)
          updatePosition(event)
        }}
        onPointerMove={(event) => {
          if (!disabled && event.currentTarget.hasPointerCapture(event.pointerId)) updatePosition(event)
        }}
        onPointerUp={(event) => {
          if (event.currentTarget.hasPointerCapture(event.pointerId)) {
            event.currentTarget.releasePointerCapture(event.pointerId)
          }
        }}
        onKeyDown={(event) => {
          if (disabled || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return
          event.preventDefault()
          event.stopPropagation()
          const step = event.shiftKey ? 0.1 : 0.01
          update({
            ...hsv,
            s: Math.max(0, Math.min(1, hsv.s + (event.key === 'ArrowRight' ? step : event.key === 'ArrowLeft' ? -step : 0))),
            v: Math.max(0, Math.min(1, hsv.v + (event.key === 'ArrowUp' ? step : event.key === 'ArrowDown' ? -step : 0))),
          })
        }}
      >
        <span
          aria-hidden
          className="category-color-cursor pointer-events-none absolute size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white shadow-sm"
          style={{ left: `${hsv.s * 100}%`, top: `${(1 - hsv.v) * 100}%`, backgroundColor: preview }}
        />
      </div>
      <AppearanceLinearSlider
        min={0}
        max={360}
        step={1}
        value={hsv.h}
        onChange={(h) => update({ ...hsv, h })}
        label="Hue"
        valueText={`${Math.round(hsv.h)}°`}
        disabled={disabled}
        trackColors={HUE_COLORS}
        glassAtRest
        showTicks={false}
      />
      <div className="flex items-center gap-2">
        <span aria-hidden className="size-5 shrink-0 rounded-full border border-black/5" style={{ backgroundColor: preview }} />
        <input
          type="text"
          aria-label="Hex color"
          aria-invalid={!validHex}
          value={hex}
          maxLength={7}
          spellCheck={false}
          autoComplete="off"
          disabled={disabled}
          onChange={(event) => {
            setHex(event.target.value)
            const normalized = normalizeHex(event.target.value)
            if (normalized) setHsv(hexToHsv(normalized))
          }}
          onKeyDown={(event) => {
            if (event.key !== 'Enter') return
            event.preventDefault()
            event.stopPropagation()
            if (validHex && !disabled) onApply(validHex)
          }}
          className="h-7 min-w-0 flex-1 rounded-md border-0 bg-surface-soft px-2 text-[11px] text-secondary-text outline-none focus:bg-muted aria-invalid:text-red-ink"
        />
        <button
          type="button"
          aria-label="Pick color from screen"
          title={EyeDropper ? 'Pick color from screen' : 'Screen color picker is unavailable'}
          disabled={disabled || !EyeDropper}
          onClick={pickColor}
          className="flex size-7 shrink-0 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-strong focus-visible:bg-muted focus-visible:outline-none disabled:opacity-40"
        >
          <Pipette aria-hidden className="size-3.5" strokeWidth={1.5} />
        </button>
      </div>
      <div className="mt-3 flex justify-end">
        <Button
          type="button"
          variant="secondary"
          size="xs"
          className="rounded-full border-0 bg-primary text-primary-foreground hover:bg-primary/90"
          disabled={disabled || !validHex}
          onClick={() => validHex && onApply(validHex)}
        >
          Apply
        </Button>
      </div>
    </>
  )
}

export function CategoryColorPicker({
  value,
  group = false,
  triggerClassName,
  markerClassName,
  disabled = false,
  onChange,
}: {
  value: string
  group?: boolean
  triggerClassName?: string
  markerClassName?: string
  disabled?: boolean
  onChange: (value: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [custom, setCustom] = useState(false)
  const [picking, setPicking] = useState(false)
  const select = (color: string) => {
    if (disabled) return
    onChange(color)
    setOpen(false)
  }

  return (
    <Popover open={open} onOpenChange={(nextOpen) => { setOpen(nextOpen); setCustom(false) }}>
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={disabled}
          aria-label="Change color"
          className={cn("mr-1.5 flex size-4 shrink-0 items-center justify-center rounded-sm bg-transparent transition-transform focus-visible:scale-110 focus-visible:outline-none", triggerClassName)}
        >
          <CategoryTreeMarker color={value} group={group} className={markerClassName} />
        </button>
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="start"
        className={custom ? 'w-[232px] p-3' : 'w-auto p-2'}
        onInteractOutside={(event) => { if (picking) event.preventDefault() }}
        onEscapeKeyDown={(event) => { if (picking) event.preventDefault() }}
      >
        {custom ? (
          <CustomColorEditor
            value={value}
            disabled={disabled}
            onApply={select}
            onPickingChange={setPicking}
          />
        ) : (
          <div className="grid grid-cols-5 gap-1.5">
            {CATEGORY_COLORS.slice(0, 9).map((swatch) => (
              <button
                key={swatch}
                type="button"
                disabled={disabled}
                aria-label={`Set color ${swatch}`}
                aria-pressed={value.toLowerCase() === swatch.toLowerCase()}
                className="flex size-5 items-center justify-center rounded-full border border-black/5 transition-transform focus-visible:scale-110 focus-visible:outline-none"
                style={{ backgroundColor: swatch }}
                onClick={() => select(swatch)}
              >
                {value.toLowerCase() === swatch.toLowerCase() ? (
                  <Check aria-hidden className="size-3 text-white drop-shadow-sm" strokeWidth={2.5} />
                ) : null}
              </button>
            ))}
            <button
              type="button"
              disabled={disabled}
              aria-label="Custom color"
              className="category-color-custom size-5 rounded-full border border-black/5 transition-transform focus-visible:scale-110 focus-visible:outline-none"
              onClick={() => setCustom(true)}
            />
          </div>
        )}
      </VestrySelectionMenuContent>
    </Popover>
  )
}
