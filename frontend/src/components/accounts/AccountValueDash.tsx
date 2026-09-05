/** Quiet placeholder for unavailable account values; never a numeric minus sign. */
export function AccountValueDash({ title }: { title?: string }) {
  return (
    <span className="inline-block opacity-50" title={title}>
      –
    </span>
  )
}
