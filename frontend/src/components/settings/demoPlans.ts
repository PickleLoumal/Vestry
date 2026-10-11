export const DEMO_PLANS = [
  { id: 'starter', name: 'Starter', monthlyPrice: 9, tokenLimit: 250_000_000 },
  { id: 'pro', name: 'Pro', monthlyPrice: 49, tokenLimit: 1_000_000_000 },
  { id: 'max', name: 'Max', monthlyPrice: 199, tokenLimit: 2_000_000_000 },
] as const

export type DemoPlan = (typeof DEMO_PLANS)[number]
