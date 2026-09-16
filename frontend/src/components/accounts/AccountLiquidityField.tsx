import { ElasticSwitch } from '@/components/ui/elastic-switch'
import { Label } from '@/components/ui/label'
import { workspaceFormLabelClassName } from '@/components/ui/workspace-form-dialog'
import { useId } from 'react'

export function AccountLiquidityField({
  value,
  onChange,
  disabled = false,
}: {
  value: boolean
  onChange: (value: boolean) => void
  disabled?: boolean
}) {
  const id = useId()
  return (
    <div className="flex min-h-8 items-center justify-between gap-3">
      <Label htmlFor={id} className={workspaceFormLabelClassName}>
        {value ? 'Liquid' : 'Non-liquid'}
      </Label>
      <ElasticSwitch
        id={id}
        ariaLabel="Liquidity"
        checked={value}
        onChange={onChange}
        disabled={disabled}
      />
    </div>
  )
}
