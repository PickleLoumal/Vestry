import { FactSpan } from '@/components/widgets/FactSpan'

import {
  AFFORDABILITY_FACTS,
  AFFORDABILITY_VERIFICATIONS,
  type AffordabilityFactName,
} from '../demo-data/affordability'

export function AffordabilityFactSpan({ name }: { name: AffordabilityFactName }) {
  return (
    <FactSpan fact={AFFORDABILITY_FACTS[name]} verification={AFFORDABILITY_VERIFICATIONS[name]} />
  )
}
