import { BudgetSection } from '@/components/landing/feature-sections/budget/BudgetSection'
import { LandingNav } from '@/components/landing/LandingNav'
import { DEMO_LOOKUP_DATA } from '@/components/landing/mockData'
import { ToolPermissionCardLookupDataProvider } from '@/components/tool-permission/ToolPermissionCard'

export function BudgetPage() {
  return (
    <main className="min-h-screen bg-background font-sans text-[16px] font-normal text-foreground tracking-[-0.01em]">
      <LandingNav />
      <ToolPermissionCardLookupDataProvider value={DEMO_LOOKUP_DATA}>
        <BudgetSection />
      </ToolPermissionCardLookupDataProvider>
    </main>
  )
}

export default BudgetPage
