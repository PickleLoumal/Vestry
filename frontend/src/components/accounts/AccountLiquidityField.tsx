import { ElasticSwitch } from '@/components/ui/elastic-switch'

export function AccountLiquidityField({
  value,
  onChange,
  disabled = false,
  id,
}: {
  value: boolean
  onChange: (value: boolean) => void
  disabled?: boolean
  id?: string
}) {
  return (
    <div className="flex items-center gap-2">
      <ElasticSwitch
        id={id}
        ariaLabel="Liquidity"
        checked={value}
        onChange={onChange}
        disabled={disabled}
      />
      <span className="text-sm text-muted-foreground">{value ? 'Yes' : 'No'}</span>
    </div>
  )
}
