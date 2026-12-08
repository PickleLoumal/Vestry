import { useMemo } from 'react'
import type { CSSProperties, ReactNode } from 'react'
import './CodexAnalysisShell.css'

type TerminalStatus = 'running' | 'succeeded' | 'failed' | 'cancelled' | 'unknown'

export type CodexAnalysisShellProps = {
  command: string
  output: ReactNode
  outputDetails?: ReactNode
  prompt?: string
  status: TerminalStatus
  exitCode: number | null
  validationMessage?: string | null
}

type AnsiState = {
  foreground: string | null
  background: string | null
  bold: boolean
  dim: boolean
  italic: boolean
  underline: boolean
  hidden: boolean
  strikethrough: boolean
  reverse: boolean
}

type AnsiSegment = {
  text: string
  state: AnsiState
}

const ANSI_COLORS = ['black', 'red', 'green', 'yellow', 'blue', 'magenta', 'cyan', 'white'] as const

const ANSI_PALETTE = [0, 95, 135, 175, 215, 255] as const

const initialAnsiState = (): AnsiState => ({
  foreground: null,
  background: null,
  bold: false,
  dim: false,
  italic: false,
  underline: false,
  hidden: false,
  strikethrough: false,
  reverse: false,
})

const cloneAnsiState = (state: AnsiState): AnsiState => ({ ...state })

const normalizeTerminalText = (value: string): string => {
  let text = value.replace(/\r+\n/g, '\n')
  while (/\r./.test(text)) {
    text = text.replace(/^([^\r\n]*)\r+([^\r\n]+)/gm, (_match, before: string, after: string) =>
      after.concat(before.slice(after.length))
    )
  }
  const backspaceExpression = new RegExp(`[^\\n]${String.fromCharCode(8)}`, 'gm')
  let previous = ''
  do {
    previous = text
    text = text.replace(backspaceExpression, '')
  } while (text.length < previous.length)
  return text
}

const paletteColor = (index: number): string | null => {
  if (index < 0 || index > 255) return null
  if (index < 16) {
    const bright = index >= 8 ? 'bright-' : ''
    return `class:${bright}${ANSI_COLORS[index % 8]}`
  }
  if (index < 232) {
    const offset = index - 16
    const red = ANSI_PALETTE[Math.floor(offset / 36)]
    const green = ANSI_PALETTE[Math.floor((offset % 36) / 6)]
    const blue = ANSI_PALETTE[offset % 6]
    return `rgb:${red},${green},${blue}`
  }
  const gray = 8 + (index - 232) * 10
  return `rgb:${gray},${gray},${gray}`
}

const applyAnsiDecoration = (state: AnsiState, code: number): boolean => {
  switch (code) {
    case 0:
      Object.assign(state, initialAnsiState())
      return true
    case 1:
      state.bold = true
      return true
    case 2:
      state.dim = true
      return true
    case 3:
      state.italic = true
      return true
    case 4:
      state.underline = true
      return true
    case 7:
      state.reverse = true
      return true
    case 8:
      state.hidden = true
      return true
    case 9:
      state.strikethrough = true
      return true
    case 22:
      state.bold = false
      state.dim = false
      return true
    case 23:
      state.italic = false
      return true
    case 24:
      state.underline = false
      return true
    case 27:
      state.reverse = false
      return true
    case 28:
      state.hidden = false
      return true
    case 29:
      state.strikethrough = false
      return true
    default:
      return false
  }
}

const applyStandardAnsiColor = (state: AnsiState, code: number): boolean => {
  if (code >= 30 && code <= 37) state.foreground = `class:${ANSI_COLORS[code - 30]}`
  else if (code === 39) state.foreground = null
  else if (code >= 40 && code <= 47) state.background = `class:${ANSI_COLORS[code - 40]}`
  else if (code === 49) state.background = null
  else if (code >= 90 && code <= 97) {
    state.foreground = `class:bright-${ANSI_COLORS[code - 90]}`
  } else if (code >= 100 && code <= 107) {
    state.background = `class:bright-${ANSI_COLORS[code - 100]}`
  } else return false
  return true
}

const applyExtendedAnsiColor = (
  state: AnsiState,
  values: number[],
  index: number,
  target: 'foreground' | 'background'
): number => {
  const mode = values[index + 1]
  if (mode === 5) {
    const paletteIndex = values[index + 2]
    const color = paletteIndex === undefined ? null : paletteColor(paletteIndex)
    if (color) state[target] = color
    return index + 2
  }
  if (mode !== 2) return index
  const red = values[index + 2]
  const green = values[index + 3]
  const blue = values[index + 4]
  if (
    red !== undefined &&
    green !== undefined &&
    blue !== undefined &&
    [red, green, blue].every((value) => value >= 0 && value <= 255)
  ) {
    state[target] = `rgb:${red},${green},${blue}`
    return index + 4
  }
  return index
}

const applyAnsiCodes = (state: AnsiState, codes: number[]) => {
  const values = codes.length > 0 ? [...codes] : [0]
  for (let index = 0; index < values.length; index += 1) {
    const code = values[index]
    if (code === undefined || applyAnsiDecoration(state, code)) continue
    if (applyStandardAnsiColor(state, code)) continue
    if (code === 38 || code === 48) {
      index = applyExtendedAnsiColor(
        state,
        values,
        index,
        code === 38 ? 'foreground' : 'background'
      )
    }
  }
}

const parseAnsi = (value: string): AnsiSegment[] => {
  const text = normalizeTerminalText(value)
  const state = initialAnsiState()
  const segments: AnsiSegment[] = []
  const expression = new RegExp(`${String.fromCharCode(27)}\\[([0-9;]*)m`, 'g')
  let cursor = 0
  for (const match of text.matchAll(expression)) {
    const index = match.index ?? 0
    if (index > cursor) {
      segments.push({ text: text.slice(cursor, index), state: cloneAnsiState(state) })
    }
    const codes = match[1]
      ? match[1].split(';').map((part) => Number.parseInt(part || '0', 10))
      : [0]
    applyAnsiCodes(state, codes)
    cursor = index + match[0].length
  }
  if (cursor < text.length)
    segments.push({ text: text.slice(cursor), state: cloneAnsiState(state) })
  return segments
}

const ansiColorPresentation = (
  value: string | null,
  side: 'foreground' | 'background'
): { className?: string; style?: CSSProperties } => {
  if (!value) return {}
  if (value.startsWith('class:')) {
    return {
      className: `ansi-${value.slice('class:'.length)}-${side === 'foreground' ? 'fg' : 'bg'}`,
    }
  }
  const color = `rgb(${value.slice('rgb:'.length).replaceAll(',', ' ')})`
  return { style: side === 'foreground' ? { color } : { backgroundColor: color } }
}

const renderAnsiSegment = (segment: AnsiSegment, index: number): ReactNode => {
  let foreground = segment.state.foreground
  let background = segment.state.background
  if (segment.state.reverse) [foreground, background] = [background, foreground]
  const foregroundPresentation = ansiColorPresentation(foreground, 'foreground')
  const backgroundPresentation = ansiColorPresentation(background, 'background')
  const className = [foregroundPresentation.className, backgroundPresentation.className]
    .filter(Boolean)
    .join(' ')
  const decorations = [
    segment.state.underline ? 'underline' : null,
    segment.state.strikethrough ? 'line-through' : null,
  ].filter(Boolean)
  const style: CSSProperties = {
    ...foregroundPresentation.style,
    ...backgroundPresentation.style,
    ...(segment.state.bold ? { fontWeight: 'bold' } : {}),
    ...(segment.state.dim ? { opacity: 0.5 } : {}),
    ...(segment.state.italic ? { fontStyle: 'italic' } : {}),
    ...(segment.state.hidden ? { visibility: 'hidden' } : {}),
    ...(decorations.length > 0 ? { textDecorationLine: decorations.join(' ') } : {}),
  }
  return (
    <span className={className || undefined} key={`${index}-${segment.text.length}`} style={style}>
      {segment.text}
    </span>
  )
}

const AnsiCode = ({ children, className }: { children: string; className?: string }) => {
  const segments = useMemo(() => parseAnsi(children), [children])
  return <code className={className}>{segments.map(renderAnsiSegment)}</code>
}

const CodexSuccessIcon = () => (
  <svg aria-hidden="true" className="cw-terminal-success-icon" fill="none" viewBox="0 0 17 17">
    <path
      d="M12.8961 3.64101C13.1297 3.41418 13.4984 3.37523 13.7779 3.56581C14.0571 3.75635 14.1554 4.11331 14.0299 4.41347L13.9615 4.53847L7.71151 13.7045C7.59411 13.8767 7.4063 13.9877 7.19881 14.0072C6.99136 14.0267 6.78564 13.9533 6.63826 13.806L2.88826 10.056L2.79842 9.9457C2.6192 9.67407 2.64927 9.30496 2.88826 9.06581C3.12738 8.82669 3.49647 8.79676 3.76815 8.97597L3.8785 9.06581L7.03084 12.2182L12.8053 3.74941L12.8961 3.64101Z"
      fill="currentColor"
    />
  </svg>
)

const terminalFooter = (
  status: TerminalStatus,
  exitCode: number | null,
  validationMessage: string | null
): ReactNode => {
  if (status === 'unknown') return <span>Result unavailable</span>
  if (status === 'running') return null
  if (status === 'cancelled') return <span>Stopped</span>
  if (validationMessage) return <span>{validationMessage}</span>
  if (status === 'succeeded') {
    return (
      <span className="cw-terminal-footer-status">
        <CodexSuccessIcon />
        <span>Success</span>
      </span>
    )
  }
  return <span>Exit code {exitCode ?? 'unknown'}</span>
}

/**
 * Source-faithful adaptation of Codex's embedded Shell/Shell.Footer surface.
 * The host owns only the canonical Vestry result projection; DOM, tokens,
 * ANSI treatment, scroll geometry, footer labels, and SVG follow the recovered component.
 */
export const CodexAnalysisShell = ({
  command,
  output,
  outputDetails,
  status,
  exitCode,
  validationMessage = null,
  prompt = '$',
}: CodexAnalysisShellProps) => {
  const visibleOutput = typeof output === 'string' && !output.trim() && status !== 'running' ? 'No output' : output
  return (
    <div className="cw-terminal-block" data-analysis-command-surface>
      <div aria-label={`${prompt} ${command}`} className="cw-terminal-command">
        <span className="cw-terminal-prompt">{prompt}</span>
        <AnsiCode>{command}</AnsiCode>
      </div>
      <div className="cw-terminal-output" data-analysis-command-output>
        {typeof visibleOutput === 'string'
          ? <AnsiCode className="cw-terminal-output-inner">{visibleOutput}</AnsiCode>
          : <code className="cw-terminal-output-inner">{visibleOutput}</code>}
      </div>
      {outputDetails}
      <div className="cw-terminal-footer">{terminalFooter(status, exitCode, validationMessage)}</div>
    </div>
  )
}
