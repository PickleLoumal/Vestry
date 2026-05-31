import type { ReactNode } from 'react'

import { FactSpan } from '@/components/widgets/FactSpan'
import type { FactRow, VerifiedClaim } from '@/shared/api/streaming'

export type InlineFactRenderCtx = {
  factLookup: ReadonlyMap<string, FactRow>
  claimLookup: ReadonlyMap<string, VerifiedClaim>
  selectedFactId?: string | null
  onFactSelect?: (factId: string) => void
}

const INLINE_FACT_REF_RE = /(?:\[ref:([A-Za-z0-9_:-]+)\]|\{\{FACT:([^}]+)\}\})/g

export const renderInlineFactRefs = (
  text: string,
  ctx: InlineFactRenderCtx,
  keyPrefix: string
): ReactNode => {
  const nodes: ReactNode[] = []
  let cursor = 0

  for (const [index, match] of Array.from(text.matchAll(INLINE_FACT_REF_RE)).entries()) {
    const factId = (match[1] ?? match[2] ?? '').trim()
    const tokenIndex = match.index ?? 0
    if (tokenIndex > cursor) {
      nodes.push(text.slice(cursor, tokenIndex))
    }
    const fact = ctx.factLookup.get(factId)
    if (fact) {
      nodes.push(
        <FactSpan
          key={`${keyPrefix}-fact-${index}-${factId}`}
          fact={fact}
          verification={ctx.claimLookup.get(factId) ?? null}
          selected={ctx.selectedFactId === fact.id}
          onSelect={ctx.onFactSelect}
        />
      )
    } else {
      nodes.push(match[0])
    }
    cursor = tokenIndex + match[0].length
  }

  if (cursor < text.length) {
    nodes.push(text.slice(cursor))
  }
  return nodes.length > 0 ? nodes : text
}
