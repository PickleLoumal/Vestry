import { EmptyFilterIllustration } from '@/components/ui/empty-filter-illustration'

/** Empty state when active tag/category filters match zero journal rows. */
export function FilteredTransactionsEmpty() {
  return (
    <div
      className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center"
      data-filtered-empty
      role="status"
    >
      <EmptyFilterIllustration />
      <p className="text-[13px] tracking-[-0.01em] text-muted-foreground">
        No transactions matching the filters
      </p>
    </div>
  )
}
