// Approved imagegen assets; the selection check retains its recovered source.
// Research and visual lineage: ChatApprovalModeControl.provenance.md.
import type { SVGProps } from 'react'
import reviewApprovalImage from './assets/approval/review-approve-soft-v1.png'
import delegatedAdvisorImage from './assets/approval/delegate-advisor-soft-v1.png'

export function ReviewApprovalIcon(props: SVGProps<SVGSVGElement>) {
  return (
    <svg width="20" height="20" viewBox="0 0 20 20" fill="none" {...props} aria-hidden="true">
      <image href={reviewApprovalImage} x="-2" y="-2" width="24" height="24" />
    </svg>
  )
}

export function DelegatedAdvisorIcon(props: SVGProps<SVGSVGElement>) {
  return (
    <svg width="20" height="20" viewBox="0 0 20 20" fill="none" {...props} aria-hidden="true">
      <image href={delegatedAdvisorImage} x="-2" y="-2" width="24" height="24" />
    </svg>
  )
}

export function CodexApprovalCheckIcon(props: SVGProps<SVGSVGElement>) {
  return (
    <svg width="17" height="17" viewBox="0 0 17 17" fill="none" {...props} aria-hidden="true">
      <path
        d="M12.8961 3.64101C13.1297 3.41418 13.4984 3.37523 13.7779 3.56581C14.0571 3.75635 14.1554 4.11331 14.0299 4.41347L13.9615 4.53847L7.71151 13.7045C7.59411 13.8767 7.4063 13.9877 7.19881 14.0072C6.99136 14.0267 6.78564 13.9533 6.63826 13.806L2.88826 10.056L2.79842 9.9457C2.6192 9.67407 2.64927 9.30496 2.88826 9.06581C3.12738 8.82669 3.49647 8.79676 3.76815 8.97597L3.8785 9.06581L7.03084 12.2182L12.8053 3.74941L12.8961 3.64101Z"
        fill="currentColor"
      />
    </svg>
  )
}
