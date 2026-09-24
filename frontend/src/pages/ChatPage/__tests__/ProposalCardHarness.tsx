import { useState } from 'react'
import { ToolPermissionCard as Card, type ToolPermissionCardProps } from '../ToolPermissionCard'

export function ToolPermissionCard(props: ToolPermissionCardProps) {
  const [host, setHost] = useState<HTMLDivElement | null>(null)
  return (
    <>
      <div data-testid="proposal-transcript">
        {props.proposalGroup !== undefined ? (
          <Card {...props} decisionContainer={host} />
        ) : (
          <Card {...props} />
        )}
      </div>
      <div ref={setHost} data-testid="proposal-composer-actions" />
    </>
  )
}
