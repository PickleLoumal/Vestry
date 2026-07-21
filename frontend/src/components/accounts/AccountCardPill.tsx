/**
 * Compatibility export. New account-identity surfaces should import
 * `VestryAccountPill` directly so the system component remains discoverable.
 */
export {
  VestryAccountPill as AccountCardPill,
  formatAccountCardPillLabel,
  formatMaskedCardLast4,
} from './VestryAccountPill'
export type { VestryAccountPillSize, VestryAccountPillVariant } from './VestryAccountPill'
