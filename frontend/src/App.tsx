import { DesktopWorkspaceBridge } from './components/desktop/DesktopWorkspaceBridge'
import { AccountArchiveStateProvider } from './components/accounts/AccountArchiveState'
import { NavigationDataWarmup } from './components/layout/navigationPrefetch'
import {
  MobilePage,
  LandingPage,
  ArticlesPage,
  AutomationsPage,
  AutomationDetailPage,
  AutomationFormPage,
  BudgetPage,
  ResearchPage,
  LoginPage,
  OverviewPage,
  OverviewMetricDetailPage,
  TransactionsPage,
  GoalsPage,
  GoalCreatePage,
  GoalDetailPage,
  ChatPage,
  AccountsPage,
  AccountDetailPage,
  BudgetingPage,
  CategoriesPage,
  InstallmentsPage,
  SubscriptionsPage,
  SubscriptionDetailPage,
  SkillsPage,
  PluginsPage,
  PluginDetailPage,
  MemoryManagerPage,
  SuggestedPromptsSettingsPage,
  MemorySettingsPage,
  DreamMemoryPage,
  ProfilePage,
  PrivacyDiagnosticsPage,
  AiUsagePage,
  PlanUsagePage,
  AiModelsPage,
  ArchivedChatsPage,
  OnboardingPage,
  DesktopSettingsPage,
  IconSettingsPage,
  AppearanceSettingsPage,
} from './routePages'
import { NavigationStateProvider } from './components/layout/NavigationState'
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
import { AppUpdatesBridge } from '@/features/updates/AppUpdatesBridge'
import { OnboardingGate } from '@/features/onboarding/OnboardingGate'
import { beforeSendAnalyticsEvent } from '@/lib/analytics'
import { isLocalAppMode } from '@/shared/api/runtime'
import { appQueryClient } from '@/lib/appQueryClient'
import { QueryClientProvider } from '@tanstack/react-query'
import { Analytics } from '@vercel/analytics/react'
import { Suspense, useEffect } from 'react'
import { BrowserRouter, Navigate, Outlet, Route, Routes, useNavigate } from 'react-router'
import { AppLayout } from './components/layout/AppLayout'
import { SettingsLayout } from './components/layout/SettingsLayout'
import { SettingsShortcut } from './components/layout/SettingsShortcut'
import { useMarketData } from './hooks/useMarketData'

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
      <NavigationStateProvider>
        <DesktopWorkspaceBridge />
        <DesktopMenuBarBridge />
        <SettingsShortcut />
        <NavigationDataWarmup>
          <AccountArchiveStateProvider>
            <Outlet />
          </AccountArchiveStateProvider>
        </NavigationDataWarmup>
      </NavigationStateProvider>
    </>
  )
}

function AuthenticatedAppLayout() {
  const { marketData, marketLoading } = useMarketData()
  return <AppLayout marketData={marketData} marketLoading={marketLoading} />
}

function AppContent() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-background" aria-busy="true" />}>
      <Routes>
        <Route
          path="/"
          element={isLocalAppMode() ? <Navigate to="/overview" replace /> : <LandingPage />}
        />
        <Route path="/articles" element={<ArticlesPage />} />
        <Route path="/budget" element={<BudgetPage />} />
        <Route path="/research" element={<ResearchPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route element={<RequireUser />}>
          <Route element={<DesktopAuthenticatedBridge />}>
            <Route element={<OnboardingGate />}>
              <Route path="/onboarding" element={<OnboardingPage />} />
              <Route element={<AuthenticatedAppLayout />}>
                <Route path="/overview" element={<OverviewPage />} />
                <Route path="/overview/:metric" element={<OverviewMetricDetailPage />} />
                <Route path="/transactions" element={<TransactionsPage />} />
                <Route path="/goals" element={<GoalsPage />} />
                <Route path="/goals/new" element={<GoalCreatePage />} />
                <Route path="/goals/:goalId" element={<GoalDetailPage />} />
                <Route path="/plugins" element={<PluginsPage />} />
                <Route path="/plugins/:pluginId" element={<PluginDetailPage />} />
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
                <Route path="/settings" element={<SettingsLayout />}>
                  <Route index element={<Navigate to="general" replace />} />
                  <Route path="profile" element={<ProfilePage />} />
                  <Route path="general" element={<DesktopSettingsPage />} />
                  <Route path="icons" element={<IconSettingsPage />} />
                  <Route path="appearance" element={<AppearanceSettingsPage />} />
                  <Route path="desktop" element={<Navigate to="/settings/general" replace />} />
                  <Route path="data-controls" element={<PrivacyDiagnosticsPage />} />
                  <Route path="privacy" element={<Navigate to="/settings/data-controls" replace />} />
                  <Route path="ai-models" element={<AiModelsPage />} />
                  <Route path="ai-providers" element={<Navigate to="/settings/ai-models" replace />} />
                  <Route path="ai-usage" element={<AiUsagePage />} />
                  <Route path="plan-usage" element={<PlanUsagePage />} />
                  <Route path="categories" element={<Navigate to="/categories" replace />} />
                  <Route path="imports/csv" element={<Navigate to="/settings/general" replace />} />
                  <Route path="skills" element={<SkillsPage />} />
                  <Route path="memory" element={<MemorySettingsPage />} />
                  <Route path="suggested-prompts" element={<SuggestedPromptsSettingsPage />} />
                  <Route
                    path="danger-zone"
                    element={<Navigate to="/settings/data-controls#settings-reset-data" replace />}
                  />
                  <Route path="memory/dream" element={<DreamMemoryPage />} />
                  <Route path="tools" element={<Navigate to="/settings/skills" replace />} />
                  <Route path="archived-chats" element={<ArchivedChatsPage />} />
                </Route>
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
    <QueryClientProvider client={appQueryClient}>
      <BrowserRouter>
        <DesktopNavigationBridge />
        <DesktopUpdateProgress />
        <DesktopBackendBridge />
        <UserAuthProvider>
          <AppUpdatesBridge />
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
