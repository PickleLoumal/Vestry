import type { FileDiffMetadata } from '@pierre/diffs'
import type { CSSProperties } from 'react'

/** Shared rendering scale for Markdown memory diffs. */
export const MEMORY_DIFF_STYLE: CSSProperties & Record<`--diffs-${string}`, string> = {
  '--diffs-font-size': '12px',
  '--diffs-line-height': '24px',
  '--diffs-font-family': '"SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace',
  '--diffs-light-bg': 'var(--background)',
  '--diffs-dark-bg': 'var(--background)',
  '--diffs-light': 'var(--foreground)',
  '--diffs-dark': 'var(--foreground)',
  '--diffs-light-addition-color': '#01A240',
  '--diffs-light-deletion-color': '#E02E2A',
}

export function countDiffLines(fileDiff: FileDiffMetadata) {
  return fileDiff.hunks.reduce(
    (total, hunk) => ({
      additions: total.additions + hunk.additionLines,
      deletions: total.deletions + hunk.deletionLines,
    }),
    { additions: 0, deletions: 0 }
  )
}
