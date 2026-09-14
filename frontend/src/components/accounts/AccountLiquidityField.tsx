import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import {
  workspaceAccountFormSelectTriggerClassName,
  workspaceFormLabelClassName,
} from '@/components/ui/workspace-form-dialog'
import { useId } from 'react'

export function AccountLiquidityField({
  value,
  onChange,
  disabled = false,
}: {
  value: boolean | null
  onChange: (value: boolean | null) => void
  disabled?: boolean
}) {
  const id = useId()
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={id} className={workspaceFormLabelClassName}>
        Liquidity
      </Label>
      <Select
        disabled={disabled}
        value={value === null ? 'unknown' : value ? 'liquid' : 'illiquid'}
        onValueChange={(next) => onChange(next === 'unknown' ? null : next === 'liquid')}
      >
        <SelectTrigger id={id} className={workspaceAccountFormSelectTriggerClassName}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="unknown">Unclassified</SelectItem>
          <SelectItem value="liquid">Liquid — available for spending</SelectItem>
          <SelectItem value="illiquid">Non-liquid — restricted or not readily available</SelectItem>
        </SelectContent>
      </Select>
      <p className="text-xs text-muted-foreground">
        Applies to positive balances. Classify all assets to calculate liquidity and runway.
      </p>
    </div>
  )
}
