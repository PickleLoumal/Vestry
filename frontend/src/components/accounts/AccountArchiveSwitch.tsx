import { ElasticSwitch } from '@/components/ui/elastic-switch'

export function AccountArchiveSwitch(props: {
  checked: boolean
  pending: boolean
  disabled: boolean
  onChange: (checked: boolean) => void
}) {
  return <ElasticSwitch {...props} ariaLabel="Archive account" />
}
