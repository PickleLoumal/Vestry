import { type ComponentType, lazy } from 'react'

function preloadable<T extends ComponentType>(load: () => Promise<{ default: T }>) {
  let pending: ReturnType<typeof load> | undefined
  const preload = () => {
    pending ??= load().catch((error) => {
      pending = undefined
      throw error
    })
    return pending
  }
  return Object.assign(lazy(preload), { preload })
}

export const MobilePage = preloadable(() => import('@/pages/MobilePage'))

export const LandingPage = import.meta.env.VITE_VESTRY_RUNTIME_MODE === 'local_app'
  ? null
  : preloadable(() => import('@/pages/landing'))
export const ArticlesPage = preloadable(() =>
  import('@/pages/ArticlesPage').then((module) => ({ default: module.ArticlesPage }))
)
export const AutomationsPage = preloadable(() =>
  import('@/pages/AutomationsPage').then((module) => ({ default: module.AutomationsPage }))
)
export const AutomationDetailPage = preloadable(() =>
  import('@/pages/AutomationDetailPage').then((module) => ({
    default: module.AutomationDetailPage,
  }))
)
export const AutomationFormPage = preloadable(() =>
  import('@/pages/AutomationFormPage').then((module) => ({
    default: module.AutomationFormPage,
  }))
)
export const BudgetPage = preloadable(() =>
  import('@/pages/BudgetPage').then((module) => ({ default: module.BudgetPage }))
)
export const ResearchPage = preloadable(() =>
  import('@/pages/ResearchPage').then((module) => ({ default: module.ResearchPage }))
)
export const LoginPage = preloadable(() =>
  import('@/pages/LoginPage').then((module) => ({ default: module.LoginPage }))
)
export const OverviewPage = preloadable(() =>
  import('@/pages/overview').then((module) => ({ default: module.OverviewPage }))
)
export const OverviewMetricDetailPage = preloadable(() =>
  import('@/pages/overview/OverviewMetricDetailPage').then((module) => ({
    default: module.OverviewMetricDetailPage,
  }))
)
export const TransactionsPage = preloadable(() =>
  import('@/pages/TransactionsPage').then((module) => ({ default: module.TransactionsPage }))
)
export const GoalsPage = preloadable(() => import('@/pages/GoalsPage'))
export const GoalCreatePage = preloadable(() =>
  import('@/pages/GoalsPage').then((module) => ({ default: module.GoalCreatePage }))
)
export const GoalDetailPage = preloadable(() =>
  import('@/pages/GoalsPage').then((module) => ({ default: module.GoalDetailPage }))
)
export const ChatPage = preloadable(() => import('@/pages/ChatPage'))
export const AccountsPage = preloadable(() =>
  import('@/pages/AccountsPage').then((module) => ({ default: module.AccountsPage }))
)
export const AccountDetailPage = preloadable(() =>
  import('@/pages/AccountDetailPage').then((module) => ({ default: module.AccountDetailPage }))
)
export const BudgetingPage = preloadable(() =>
  import('@/pages/BudgetingPage').then((module) => ({ default: module.BudgetingPage }))
)
export const CategoriesPage = preloadable(() =>
  import('@/pages/CategoriesPage').then((module) => ({ default: module.CategoriesPage }))
)
export const InstallmentsPage = preloadable(() =>
  import('@/pages/InstallmentsPage').then((module) => ({ default: module.InstallmentsPage }))
)
export const SubscriptionsPage = preloadable(() =>
  import('@/pages/SubscriptionsPage').then((module) => ({ default: module.SubscriptionsPage }))
)
export const SubscriptionDetailPage = preloadable(() =>
  import('@/pages/SubscriptionDetailPage').then((module) => ({
    default: module.SubscriptionDetailPage,
  }))
)
export const SkillsPage = preloadable(() =>
  import('@/pages/SkillsPage').then((module) => ({ default: module.SkillsPage }))
)
export const MemoryManagerPage = preloadable(() =>
  import('@/pages/MemoryManagerPage').then((module) => ({
    default: module.MemoryManagerPage,
  }))
)
export const PluginsPage = preloadable(() =>
  import('@/pages/PluginsPage').then((module) => ({ default: module.PluginsPage }))
)
export const PluginDetailPage = preloadable(() =>
  import('@/pages/PluginsPage').then((module) => ({ default: module.PluginDetailPage }))
)
export const SuggestedPromptsSettingsPage = preloadable(() =>
  import('@/pages/SuggestedPromptsSettingsPage').then((module) => ({
    default: module.SuggestedPromptsSettingsPage,
  }))
)
export const MemorySettingsPage = preloadable(() =>
  import('@/pages/MemorySettingsPage').then((module) => ({ default: module.MemorySettingsPage }))
)
export const DreamMemoryPage = preloadable(() =>
  import('@/pages/DreamMemoryPage').then((module) => ({ default: module.DreamMemoryPage }))
)
export const ProfilePage = preloadable(() =>
  import('@/pages/ProfilePage').then((module) => ({ default: module.ProfilePage }))
)
export const PrivacyDiagnosticsPage = preloadable(() =>
  import('@/pages/PrivacyDiagnosticsPage').then((module) => ({
    default: module.PrivacyDiagnosticsPage,
  }))
)
export const AiUsagePage = preloadable(() =>
  import('@/pages/AiUsagePage').then((module) => ({ default: module.AiUsagePage }))
)
export const PlanUsagePage = preloadable(() =>
  import('@/pages/PlanUsagePage').then((module) => ({ default: module.PlanUsagePage }))
)
export const AiModelsPage = preloadable(() =>
  import('@/pages/AiModelsPage').then((module) => ({ default: module.AiModelsPage }))
)
export const ArchivedChatsPage = preloadable(() =>
  import('@/pages/ArchivedChatsPage').then((module) => ({
    default: module.ArchivedChatsPage,
  }))
)
export const OnboardingPage = preloadable(() =>
  import('@/features/onboarding/OnboardingPage').then((module) => ({
    default: module.OnboardingPage,
  }))
)
export const DesktopSettingsPage = preloadable(() =>
  import('@/pages/DesktopSettingsPage').then((module) => ({
    default: module.DesktopSettingsPage,
  }))
)

export const AppearanceSettingsPage = preloadable(() =>
  import('@/pages/AppearanceSettingsPage').then((module) => ({ default: module.AppearanceSettingsPage }))
)

export const IconSettingsPage = preloadable(() =>
  import('@/pages/IconSettingsPage').then((module) => ({ default: module.IconSettingsPage }))
)

// Exact menu destinations. Detail routes retain their own lazy entrypoints.
const menuPages = {
  '/overview': OverviewPage,
  '/accounts': AccountsPage,
  '/transactions': TransactionsPage,
  '/chat': ChatPage,
  '/budgeting': BudgetingPage,
  '/categories': CategoriesPage,
  '/goals': GoalsPage,
  '/installments': InstallmentsPage,
  '/subscriptions': SubscriptionsPage,
  '/automations': AutomationsPage,
  '/memory': MemoryManagerPage,
  '/plugins': PluginsPage,
  '/mobile': MobilePage,
  '/settings/profile': ProfilePage,
  '/settings/general': DesktopSettingsPage,
  '/settings/appearance': AppearanceSettingsPage,
  '/settings/icons': IconSettingsPage,
  '/settings/data-controls': PrivacyDiagnosticsPage,
  '/settings/ai-models': AiModelsPage,
  '/settings/ai-usage': AiUsagePage,
  '/settings/plan-usage': PlanUsagePage,
  '/settings/skills': SkillsPage,
  '/settings/memory': MemorySettingsPage,
  '/settings/memory/dream': DreamMemoryPage,
  '/settings/suggested-prompts': SuggestedPromptsSettingsPage,
  '/settings/archived-chats': ArchivedChatsPage,
} as const

export async function preloadMenuPage(href: string) {
  const pathname = href.split(/[?#]/, 1)[0]
  if (pathname.startsWith('/plugins/')) return PluginDetailPage.preload()
  await menuPages[pathname as keyof typeof menuPages]?.preload()
}
