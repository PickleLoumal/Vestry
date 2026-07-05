import { BudgetSection, LandingNav } from '@/components/landing'

export function BudgetPage() {
  return (
    <main className="min-h-screen bg-white font-sans text-[16px] font-normal text-zinc-900 tracking-[-0.01em]">
      <LandingNav />
      <BudgetSection />
    </main>
  )
}

export default BudgetPage
