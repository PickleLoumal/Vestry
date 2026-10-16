import type { AccountResponse } from '@/shared/api'
import { useRef, useState } from 'react'
import { useLocation, useNavigationType } from 'react-router'
import { AccountCardInteractive } from './AccountCardInteractive'
import { AccountCardFlight, useAccountCardFlight } from './AccountCardFlight'
import { readAccountCardOrigin } from './accountCardMotion'

/** Carry the clicked roster card into its full-size detail face. */
export function AccountCardDetailFace({
  account,
  expanded: controlledExpanded,
  onExpandedChange,
  frozen,
  faceClassName = 'account-card-detail-face',
}: {
  account: AccountResponse
  expanded?: boolean
  onExpandedChange?: (expanded: boolean) => void
  frozen?: boolean
  faceClassName?: string
}) {
  const location = useLocation()
  const navigationType = useNavigationType()
  const [localExpanded, setExpanded] = useState(false)
  const expanded = controlledExpanded ?? localExpanded
  const targetRef = useRef<HTMLDivElement>(null)
  const origin =
    navigationType === 'PUSH'
      ? readAccountCardOrigin(location.state?.accountCardOrigin, account.id)
      : null
  const { flight, finish } = useAccountCardFlight(origin, targetRef, location.key)

  return (
    <>
      <div ref={targetRef} style={{ visibility: flight ? 'hidden' : undefined }}>
        <AccountCardInteractive
          account={account}
          expanded={expanded}
          onExpandedChange={onExpandedChange ?? setExpanded}
          frozen={frozen}
          faceClassName={faceClassName}
          artworkOnly
        />
      </div>
      {flight && (
        <AccountCardFlight
          account={account}
          flight={flight}
          onComplete={finish}
          artworkOnly
          faceClassName={faceClassName}
        />
      )}
    </>
  )
}
