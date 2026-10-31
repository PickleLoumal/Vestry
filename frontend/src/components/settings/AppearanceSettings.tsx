import { ComputerIcon } from '@/components/common/computerIcon'
import {
  VestrySelectionMenuCascade,
  VestrySelectionMenuNavRow,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { Moon02Icon, Sun03Icon } from '@hugeicons/core-free-icons'
import { NavigationIcon } from '@/components/icons/NavigationIcon'
import { useTheme } from 'next-themes'
import { useId, useRef, useState } from 'react'

const choices = [
  { value: 'light', label: 'Light', icon: Sun03Icon, vestryIcon: 'sun' },
  { value: 'dark', label: 'Dark', icon: Moon02Icon, vestryIcon: 'moon_crescent' },
  { value: 'system', label: 'System', icon: ComputerIcon, vestryIcon: 'electronics' },
] as const

/** Device-local appearance, selected from the avatar menu's L2 panel. */
export function AppearanceSettings({ open: controlledOpen, onOpenChange }: {
  open?: boolean
  onOpenChange?: (open: boolean) => void
} = {}) {
  const { theme = 'system', resolvedTheme, setTheme } = useTheme()
  const [localOpen, setLocalOpen] = useState(false)
  const open = controlledOpen ?? localOpen
  const setOpen = (value: boolean) => {
    setLocalOpen(value)
    onOpenChange?.(value)
  }
  const optionsId = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const current = choices.find((choice) => choice.value === theme) ?? choices[2]
  const close = () => {
    setOpen(false)
    trigger.current?.focus()
  }

  return (
    <>
      <VestrySelectionMenuNavRow
        ref={trigger}
        label="Appearance"
        className="sidebar-menu-typography h-[26px] gap-1.5"
        value={theme === 'system' ? `System (${resolvedTheme === 'dark' ? 'Dark' : 'Light'})` : current.label}
        icon={<NavigationIcon icon={current.vestryIcon} weight="light" classicIcon={current.icon} size={15} strokeWidth={1.6} aria-hidden />}
        active={open}
        aria-controls={open ? optionsId : undefined}
        onSelect={() => setOpen(!open)}
        onHover={() => setOpen(true)}
        onKeyDown={(event) => {
          if (event.key === 'ArrowRight') {
            event.preventDefault()
            setOpen(true)
            requestAnimationFrame(() => panel.current?.querySelector('button')?.focus())
          }
        }}
      />
      {open && (
        <VestrySelectionMenuCascade
          anchorElement={trigger.current}
          aria-label="Appearance options"
          className="pt-1"
          onKeyDown={(event) => {
            if (event.key === 'ArrowLeft' || event.key === 'Escape') {
              event.preventDefault()
              event.stopPropagation()
              close()
            }
          }}
        >
          <div ref={panel} id={optionsId}>
            {choices.map(({ value, label, icon, vestryIcon }) => (
              <VestrySelectionMenuOption
                key={value}
                className="sidebar-menu-typography h-[26px] gap-1.5"
                label={label}
                icon={<NavigationIcon icon={vestryIcon} weight="light" classicIcon={icon} size={16} strokeWidth={1.6} aria-hidden />}
                selected={theme === value}
                onSelect={() => {
                  setTheme(value)
                  close()
                }}
              />
            ))}
          </div>
        </VestrySelectionMenuCascade>
      )}
    </>
  )
}
