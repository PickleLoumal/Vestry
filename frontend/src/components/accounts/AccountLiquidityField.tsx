import { VestrySearchableSelection } from '@/components/ui/vestry-selection-menu'
import { ACCOUNT_LIQUIDITY_CLASS_OPTIONS, type AccountLiquidityClass } from './accountClassification'

export function AccountLiquidityField({ value, onChange, disabled = false }: {
  value: AccountLiquidityClass
  onChange: (value: AccountLiquidityClass) => void
  disabled?: boolean
}) {
  return <VestrySearchableSelection
    ariaLabel="Liquidity classification"
    value={value}
    onValueChange={(next) => onChange(next as AccountLiquidityClass)}
    options={[...ACCOUNT_LIQUIDITY_CLASS_OPTIONS]}
    placeholder="Classify liquidity"
    searchPlaceholder="Search liquidity class"
    emptyText="No liquidity class found"
    disabled={disabled}
  />
}
