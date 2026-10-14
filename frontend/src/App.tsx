import NotificationsPage from '@/features/notifications/NotificationsPage'
import { RequireUser } from '@/components/auth/RequireUser'
import { UserDataCacheBoundary } from '@/components/auth/UserDataCacheBoundary'
import { ChatStreamProvider } from '@/components/chat/ChatStreamProvider'
import { DesktopBackendBridge } from '@/components/desktop/DesktopBackendBridge'
import { DesktopBackupNotifications } from '@/components/desktop/DesktopBackupNotifications'
import { DesktopMenuBarBridge } from '@/components/desktop/DesktopMenuBarBridge'
import { DesktopUpdateProgress } from '@/components/desktop/DesktopUpdateProgress'
import { DevProfiler } from '@/components/dev/PerformanceMonitor'
import { BetaFeedbackProvider } from '@/components/feedback/BetaFeedbackProvider'
import { Toaster } from '@/components/ui/sonner'
import { UserAuthProvider } from '@/contexts/UserAuthContext'
import { AutomationUpdatesBridge } from '@/features/automations/AutomationUpdatesBridge'
import { OnboardingGate } from '@/features/onboarding/OnboardingGate'
import { beforeSendAnalyticsEvent } from '@/lib/analytics'
import { isLocalAppMode } from '@/shared/api/runtime'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Analytics } from '@vercel/analytics/react'
import { Suspense, lazy, useEffect } from 'react'
import { BrowserRouter, Navigate, Outlet, Route, Routes, useNavigate } from 'react-router'
import { AppLayout } from './components/layout/AppLayout'
import { SettingsLayout } from './components/layout/SettingsLayout'
import { SettingsShortcut } from './components/layout/SettingsShortcut'
import { useMarketData } from './hooks'

const MobilePage = lazy(() => import('./pages/MobilePage'))

const LandingPage = lazy(() =>
  import('./pages/landing').then((module) => ({ default: module.LandingPage }))
)
const ArticlesPage = lazy(() =>
  import('./pages/ArticlesPage').then((module) => ({ default: module.ArticlesPage }))
)
const AutomationsPage = lazy(() =>
  import('./pages/AutomationsPage').then((module) => ({ default: module.AutomationsPage }))
)
const AutomationDetailPage = lazy(() =>
  import('./pages/AutomationDetailPage').then((module) => ({
    default: module.AutomationDetailPage,
  }))
)
const AutomationFormPage = lazy(() =>
  import('./pages/AutomationFormPage').then((module) => ({
    default: module.AutomationFormPage,
  }))
)
const BudgetPage = lazy(() =>
  import('./pages/BudgetPage').then((module) => ({ default: module.BudgetPage }))
)
const ResearchPage = lazy(() =>
  import('./pages/ResearchPage').then((module) => ({ default: module.ResearchPage }))
)
const LoginPage = lazy(() =>
  import('./pages/LoginPage').then((module) => ({ default: module.LoginPage }))
)
const QuantPage = lazy(() =>
  import('./pages/quant').then((module) => ({ default: module.QuantPage }))
)
const QuantMetricDetailPage = lazy(() =>
  import('./pages/quant/QuantMetricDetailPage').then((module) => ({
    default: module.QuantMetricDetailPage,
  }))
)
const TransactionsPage = lazy(() =>
  import('./pages/TransactionsPage').then((module) => ({ default: module.TransactionsPage }))
)
const CsvImportPage = lazy(() =>
  import('./pages/CsvImportPage').then((module) => ({ default: module.CsvImportPage }))
)
const GoalsPage = lazy(() => import('./pages/GoalsPage'))
const GoalCreatePage = lazy(() =>
  import('./pages/GoalsPage').then((module) => ({ default: module.GoalCreatePage }))
)
const GoalDetailPage = lazy(() =>
  import('./pages/GoalsPage').then((module) => ({ default: module.GoalDetailPage }))
)
const ChatPage = lazy(() => import('./pages/ChatPage'))
const AccountsPage = lazy(() =>
  import('./pages/AccountsPage').then((module) => ({ default: module.AccountsPage }))
)
const AccountDetailPage = lazy(() =>
  import('./pages/AccountDetailPage').then((module) => ({ default: module.AccountDetailPage }))
)
const BudgetingPage = lazy(() =>
  import('./pages/BudgetingPage').then((module) => ({ default: module.BudgetingPage }))
)
const CategoriesPage = lazy(() =>
  import('./pages/CategoriesPage').then((module) => ({ default: module.CategoriesPage }))
)
const InstallmentsPage = lazy(() =>
  import('./pages/InstallmentsPage').then((module) => ({ default: module.InstallmentsPage }))
)
const SubscriptionsPage = lazy(() =>
  import('./pages/SubscriptionsPage').then((module) => ({ default: module.SubscriptionsPage }))
)
const SubscriptionDetailPage = lazy(() =>
  import('./pages/SubscriptionDetailPage').then((module) => ({
    default: module.SubscriptionDetailPage,
  }))
)
const SkillsPage = lazy(() =>
  import('./pages/SkillsPage').then((module) => ({ default: module.SkillsPage }))
)
const MemoryManagerPage = lazy(() =>
  import('./pages/MemoryManagerPage').then((module) => ({
    default: module.MemoryManagerPage,
  }))
)
const SuggestedPromptsSettingsPage = lazy(() =>
  import('./pages/SuggestedPromptsSettingsPage').then((module) => ({
    default: module.SuggestedPromptsSettingsPage,
  }))
)
const MemorySettingsPage = lazy(() =>
  import('./pages/MemorySettingsPage').then((module) => ({ default: module.MemorySettingsPage }))
)
const DreamMemoryPage = lazy(() =>
  import('./pages/DreamMemoryPage').then((module) => ({ default: module.DreamMemoryPage }))
)
const ProfilePage = lazy(() =>
  import('./pages/ProfilePage').then((module) => ({ default: module.ProfilePage }))
)
const PrivacyDiagnosticsPage = lazy(() =>
  import('./pages/PrivacyDiagnosticsPage').then((module) => ({
    default: module.PrivacyDiagnosticsPage,
  }))
)
const AiProviderKeysPage = lazy(() =>
  import('./pages/AiProviderKeysPage').then((module) => ({
    default: module.AiProviderKeysPage,
  }))
)
const AiUsagePage = lazy(() =>
  import('./pages/AiUsagePage').then((module) => ({ default: module.AiUsagePage }))
)
const PlanUsagePage = lazy(() =>
  import('./pages/PlanUsagePage').then((module) => ({ default: module.PlanUsagePage }))
)
const AiModelsPage = lazy(() =>
  import('./pages/AiModelsPage').then((module) => ({ default: module.AiModelsPage }))
)
const ArchivedChatsPage = lazy(() =>
  import('./pages/ArchivedChatsPage').then((module) => ({
    default: module.ArchivedChatsPage,
  }))
)
const OnboardingPage = lazy(() =>
  import('@/features/onboarding/OnboardingPage').then((module) => ({
    default: module.OnboardingPage,
  }))
)
const DesktopSettingsPage = lazy(() =>
  import('./pages/DesktopSettingsPage').then((module) => ({
    default: module.DesktopSettingsPage,
  }))
)

// Create a client
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 1000 * 60 * 5, // 5 minutes
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})

function DesktopNavigationBridge() {
  const navigate = useNavigate()

  useEffect(() => {
    return window.vestryDesktop?.onNavigate((navigationPath) => {
      navigate(navigationPath)
    })
  }, [navigate])

  return null
}

function DesktopAuthenticatedBridge() {
  return (
    <>
      <DesktopMenuBarBridge />
      <SettingsShortcut />
      <Outlet />
    </>
  )
}

function AppContent() {
  const { marketData, marketLoading } = useMarketData()

  return (
    <Suspense fallback={<div className="min-h-screen bg-background" aria-busy="true" />}>
      <Routes>
        <Route
          path="/"
          element={isLocalAppMode() ? <Navigate to="/quant" replace /> : <LandingPage />}
        />
        <Route path="/articles" element={<ArticlesPage />} />
        <Route path="/budget" element={<BudgetPage />} />
        <Route path="/research" element={<ResearchPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route element={<RequireUser />}>
          <Route element={<DesktopAuthenticatedBridge />}>
            <Route element={<OnboardingGate />}>
              <Route path="/onboarding" element={<OnboardingPage />} />
              <Route element={<AppLayout marketData={marketData} marketLoading={marketLoading} />}>
                <Route path="/quant" element={<QuantPage />} />
                <Route path="/quant/:metric" element={<QuantMetricDetailPage />} />
                <Route path="/transactions" element={<TransactionsPage />} />
                <Route path="/goals" element={<GoalsPage />} />
                <Route path="/goals/new" element={<GoalCreatePage />} />
                <Route path="/goals/:goalId" element={<GoalDetailPage />} />
                <Route path="/plugins/*" element={<Navigate to="/chat" replace />} />
                <Route path="/notifications" element={<NotificationsPage />} />
                <Route path="/memory" element={<MemoryManagerPage />} />
                <Route path="/mobile" element={<MobilePage />} />
                <Route
                  path="/chat"
                  element={
                    <DevProfiler id="ChatPage">
                      <ChatPage />
                    </DevProfiler>
                  }
                />
                <Route path="/chat/history" element={<Navigate to="/chat" replace />} />
                <Route path="/automations" element={<AutomationsPage />} />
                <Route path="/automations/new" element={<AutomationFormPage />} />
                <Route path="/automations/:id/edit" element={<AutomationFormPage />} />
                <Route path="/automations/:id" element={<AutomationDetailPage />} />
                <Route path="/accounts" element={<AccountsPage />} />
                <Route path="/accounts/:id" element={<AccountDetailPage />} />
                <Route path="/budgeting" element={<BudgetingPage />} />
                <Route path="/categories" element={<CategoriesPage />} />
                <Route path="/installments" element={<InstallmentsPage />} />
                <Route path="/subscriptions" element={<SubscriptionsPage />} />
                <Route path="/subscriptions/:id" element={<SubscriptionDetailPage />} />
              </Route>
              <Route path="/settings" element={<SettingsLayout />}>
                <Route index element={<Navigate to="general" replace />} />
                <Route path="profile" element={<ProfilePage />} />
                <Route path="general" element={<DesktopSettingsPage />} />
                <Route path="desktop" element={<Navigate to="/settings/general" replace />} />
                <Route path="data-controls" element={<PrivacyDiagnosticsPage />} />
                <Route path="privacy" element={<Navigate to="/settings/data-controls" replace />} />
                <Route path="ai-models" element={<AiModelsPage />} />
                <Route path="ai-providers" element={<AiProviderKeysPage />} />
                <Route path="ai-usage" element={<AiUsagePage />} />
                <Route path="plan-usage" element={<PlanUsagePage />} />
                <Route path="categories" element={<Navigate to="/categories" replace />} />
                <Route path="imports/csv" element={<CsvImportPage />} />
                <Route path="skills" element={<SkillsPage />} />
                <Route path="memory" element={<MemorySettingsPage />} />
                <Route path="suggested-prompts" element={<SuggestedPromptsSettingsPage />} />
                <Route path="danger-zone" element={<Navigate to="/settings/data-controls#settings-reset-data" replace />} />
                <Route path="memory/dream" element={<DreamMemoryPage />} />
                <Route path="tools" element={<Navigate to="/settings/skills" replace />} />
                <Route path="archived-chats" element={<ArchivedChatsPage />} />
              </Route>
            </Route>
          </Route>
        </Route>
      </Routes>
    </Suspense>
  )
}

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <DesktopNavigationBridge />
        <DesktopUpdateProgress />
        <DesktopBackendBridge />
        <UserAuthProvider>
          <AutomationUpdatesBridge />
          <BetaFeedbackProvider>
            <Toaster />
            <DesktopBackupNotifications />
            <UserDataCacheBoundary>
              <ChatStreamProvider>
                <AppContent />
              </ChatStreamProvider>
            </UserDataCacheBoundary>
          </BetaFeedbackProvider>
        </UserAuthProvider>
      </BrowserRouter>
      {!isLocalAppMode() && <Analytics beforeSend={beforeSendAnalyticsEvent} />}
    </QueryClientProvider>
  )
}

export default App
