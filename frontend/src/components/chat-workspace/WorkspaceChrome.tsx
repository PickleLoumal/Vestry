import spreadsheetIcon from '@/assets/file-icons/vestry-excel-green-v1.png'
import {
  VestrySelectionMenuLabel,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { motion, useAnimationControls, useReducedMotion } from 'framer-motion'
import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { useId, useLayoutEffect, useRef } from 'react'
import assets from './codexWorkspaceAssets.json'
import { BookOpen02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import './workspaceChrome.css'

export type WorkspaceIconName = keyof typeof assets | 'memory'
/** Shared workspace icons, with Vestry's own spreadsheet illustration. */
export function WorkspaceIcon({
  name,
  className = '',
}: { name: WorkspaceIconName; className?: string }) {
  const id = useId().replace(/:/g, '')
  if (name === 'memory') return <HugeiconsIcon icon={BookOpen02Icon} className={`cw-icon ${className}`} size={16} aria-hidden="true" />
  if (name === 'spreadsheet') {
    return (
      <img
        src={spreadsheetIcon}
        alt=""
        aria-hidden="true"
        draggable={false}
        className={`cw-icon object-contain ${className}`}
      />
    )
  }
  const asset = assets[name]
  const body = asset.body.replace(/paint\d_\w+/g, (match) => `${id}-${match}`)
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      className={`cw-icon ${className}`}
      viewBox={asset.viewBox}
      fill="none"
      // biome-ignore lint/security/noDangerouslySetInnerHtml: Static SVG bodies extracted from the authorized local ASAR; no user input.
      dangerouslySetInnerHTML={{ __html: body }}
    />
  )
}

export function WorkspaceButton({
  icon,
  label,
  children,
  className = '',
  color = 'ghost',
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  icon?: WorkspaceIconName
  label: string
  color?: 'ghost' | 'secondary'
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      data-color={color}
      className={`cw-button ${!children ? 'cw-button-uniform' : ''} ${className}`}
      {...props}
    >
      {icon && <WorkspaceIcon name={icon} />}
      {children}
    </button>
  )
}

export function WorkspaceSection({
  title,
  action,
  children,
}: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="cw-section">
      <header className="cw-section-header">
        <VestrySelectionMenuLabel>{title}</VestrySelectionMenuLabel>
        {action && <span className="cw-section-actions">{action}</span>}
      </header>
      <div className="cw-section-content">
        <div className="cw-section-items">{children}</div>
      </div>
    </section>
  )
}

export function WorkspaceRow({
  icon,
  children,
  trailing,
  onClick,
  ...props
}: Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'onSelect'> & {
  icon: WorkspaceIconName
  children: ReactNode
  trailing?: ReactNode
}) {
  return (
    <VestrySelectionMenuOption
      data-slot="thread-summary-panel-item-button"
      className="disabled:cursor-default disabled:opacity-40"
      icon={<WorkspaceIcon name={icon} />}
      label={children}
      value={trailing}
      selected={false}
      showCheck={false}
      onSelect={(event) => onClick?.(event)}
      {...props}
    />
  )
}

// Codex SidePanel.Root (u2s/v2s), separate from its static PopoverContent.
const summaryStates = {
  visible: { opacity: 1, translateX: 0, scale: 1 },
  hidden: { opacity: 0, translateX: '100%', scale: 0.8 },
}
export function WorkspaceSummary({
  open,
  fullWidth,
  children,
}: {
  open: boolean
  fullWidth: boolean
  children: ReactNode
}) {
  const controls = useAnimationControls()
  const reducedMotion = useReducedMotion()
  const previousFullWidth = useRef<boolean | null>(null)
  const target = summaryStates[open ? 'visible' : 'hidden']
  useLayoutEffect(() => {
    const layoutChanged = previousFullWidth.current !== fullWidth
    previousFullWidth.current = fullWidth
    controls.stop()
    if (layoutChanged || reducedMotion) controls.set(target)
    else void controls.start(target)
  }, [controls, fullWidth, reducedMotion, target])
  return (
    <div className="cw-summary-position">
      <div className="cw-summary-inset">
        <motion.div
          id="chat-workspace-summary"
          role="region"
          aria-label="Environment and sources"
          aria-hidden={!open}
          inert={!open}
          className="cw-chrome cw-summary-motion"
          initial={target}
          animate={controls}
          transition={{ type: 'spring', duration: 0.3, bounce: 0.01 }}
        >
          <div className="cw-summary-content" data-open={open}>
            {children}
          </div>
        </motion.div>
      </div>
    </div>
  )
}
