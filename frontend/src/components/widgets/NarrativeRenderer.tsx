import { Fragment, useMemo, type ReactNode } from 'react'

import type { FactRow, NarrativeBlock, NarrativeDocument, NarrativePart } from '@/shared/api/streaming'

import { FactSpan } from './FactSpan'

interface NarrativeRendererProps {
  document?: NarrativeDocument | null
  facts?: FactRow[]
  selectedFactId?: string | null
  onFactSelect?: (factId: string) => void
}

const renderNarrativeParts = (
  parts: NarrativePart[],
  factLookup: Map<string, FactRow>,
  selectedFactId: string | null | undefined,
  onFactSelect?: (factId: string) => void
) =>
  parts.map((part, index) => {
    if (part.kind === 'text') {
      return <Fragment key={`text-${index}`}>{part.text}</Fragment>
    }

    const fact = factLookup.get(part.fact_id)

    if (!fact) {
      return (
        <span key={`fact-${index}`} data-fact-id={part.fact_id} className="text-zinc-400">
          [{part.fact_id}]
        </span>
      )
    }

    return (
      <FactSpan
        key={`fact-${index}`}
        fact={fact}
        selected={selectedFactId === fact.id}
        onSelect={onFactSelect}
      />
    )
  })

const renderBulletGroup = (
  blocks: NarrativeBlock[],
  factLookup: Map<string, FactRow>,
  selectedFactId: string | null | undefined,
  onFactSelect?: (factId: string) => void
) => (
  <ul key={blocks[0]?.id ?? 'bullet-group'} className="mb-4 list-outside list-disc pl-6 space-y-2">
    {blocks.map((block) => (
      <li key={block.id} className="text-[16px] font-normal text-zinc-900 leading-7">
        {renderNarrativeParts(block.parts, factLookup, selectedFactId, onFactSelect)}
      </li>
    ))}
  </ul>
)

export const NarrativeRenderer = ({
  document,
  facts = [],
  selectedFactId,
  onFactSelect,
}: NarrativeRendererProps) => {
  const blocks = document?.blocks ?? []
  const factLookup = useMemo(() => new Map(facts.map((fact) => [fact.id, fact])), [facts])

  const renderedBlocks = useMemo(() => {
    const nodes: ReactNode[] = []

    for (let index = 0; index < blocks.length; index += 1) {
      const block = blocks[index]

      if (!block) {
        continue
      }

      if (block.type === 'bullet_item') {
        const bulletGroup: NarrativeBlock[] = [block]
        let cursor = index + 1

        while (cursor < blocks.length) {
          const nextBlock = blocks[cursor]
          if (!nextBlock || nextBlock.type !== 'bullet_item') {
            break
          }

          bulletGroup.push(nextBlock)
          cursor += 1
        }

        nodes.push(renderBulletGroup(bulletGroup, factLookup, selectedFactId, onFactSelect))
        index = cursor - 1
        continue
      }

      if (block.type === 'heading') {
        nodes.push(
          <h3 key={block.id} className="mt-6 mb-3 first:mt-0 text-[15px] font-semibold text-zinc-900 tracking-tight">
            {renderNarrativeParts(block.parts, factLookup, selectedFactId, onFactSelect)}
          </h3>
        )
        continue
      }

      nodes.push(
        <p key={block.id} className="mb-4 last:mb-0 text-[16px] font-normal text-zinc-900 leading-7">
          {renderNarrativeParts(block.parts, factLookup, selectedFactId, onFactSelect)}
        </p>
      )
    }

    return nodes
  }, [blocks, factLookup, onFactSelect, selectedFactId])

  if (!renderedBlocks.length) {
    return null
  }

  return (
    <div className="w-full">
      <div className="max-w-none leading-relaxed">{renderedBlocks}</div>
    </div>
  )
}
