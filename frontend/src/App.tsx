import { RequireUser } from '@/components/auth/RequireUser'
import { UserDataCacheBoundary } from '@/components/auth/UserDataCacheBoundary'
import { ChatStreamProvider } from '@/components/chat/ChatStreamProvider'
import { BetaFeedbackProvider } from '@/components/feedback/BetaFeedbackProvider'
import { Toaster } from '@/components/ui/sonner'
import { AdminAuthProvider } from '@/contexts/AdminAuthContext'
import { UserAuthProvider } from '@/contexts/UserAuthContext'
import { OnboardingGate } from '@/features/onboarding/OnboardingGate'
import { OnboardingPage } from '@/features/onboarding/OnboardingPage'
import { beforeSendAnalyticsEvent } from '@/lib/analytics'
import { isLocalAppMode } from '@/shared/api/runtime'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Analytics } from '@vercel/analytics/react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AppLayout } from './components/layout/AppLayout'
import { SettingsLayout } from './components/layout/SettingsLayout'
import { useMarketData } from './hooks'
import {
  AccountDetailPage,
  AccountsPage,
  AiModelsPage,
  AiProviderKeysPage,
  AiUsagePage,
  ArchivedChatsPage,
  ArticlesPage,
  AutomationDetailPage,
  AutomationsPage,
  BloombergQuantPage,
  BudgetPage,
  BudgetingPage,
  CategoriesPage,
  ChangelogPage,
  ChatPage,
  CsvImportPage,
  DreamMemoryPage,
  GoalsPage,
  InstallmentsPage,
  LandingPage,
  LoginPage,
  MemoryManagerPage,
  PrivacyDiagnosticsPage,
  ProfilePage,
  QuantPage,
  ResearchPage,
  SkillsPage,
  SubscriptionDetailPage,
  SubscriptionsPage,
  ToolPlaygroundPage,
  TransactionsPage,
} from './pages'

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

function AppContent() {
  const { marketData, marketLoading } = useMarketData()

  return (
    <Routes>
      <Route
        path="/"
        element={isLocalAppMode() ? <Navigate to="/quant" replace /> : <LandingPage />}
      />
      <Route path="/articles" element={<ArticlesPage />} />
      <Route path="/budget" element={<BudgetPage />} />
      <Route path="/research" element={<ResearchPage />} />
      <Route path="/login" element={<LoginPage />} />
      <Route
        path="/quant/bloomberg"
        element={<BloombergQuantPage marketData={marketData} marketLoading={marketLoading} />}
      />
      <Route element={<RequireUser />}>
        <Route element={<OnboardingGate />}>
          <Route element={<AppLayout marketData={marketData} marketLoading={marketLoading} />}>
            <Route path="/onboarding" element={<OnboardingPage />} />
            <Route path="/quant" element={<QuantPage />} />
            <Route path="/transactions" element={<TransactionsPage />} />
            <Route path="/goals" element={<GoalsPage />} />
            <Route path="/chat" element={<ChatPage />} />
            <Route path="/chat/history" element={<Navigate to="/chat" replace />} />
            <Route path="/automations" element={<AutomationsPage />} />
            <Route path="/automations/:id" element={<AutomationDetailPage />} />
            <Route path="/changelog" element={<ChangelogPage />} />
            <Route path="/accounts" element={<AccountsPage />} />
            <Route path="/accounts/:id" element={<AccountDetailPage />} />
            <Route path="/installments" element={<InstallmentsPage />} />
            <Route path="/subscriptions" element={<SubscriptionsPage />} />
            <Route path="/subscriptions/:id" element={<SubscriptionDetailPage />} />
          </Route>
          <Route path="/settings" element={<SettingsLayout />}>
            <Route index element={<Navigate to="profile" replace />} />
            <Route path="profile" element={<ProfilePage />} />
            <Route path="privacy" element={<PrivacyDiagnosticsPage />} />
            <Route path="ai-models" element={<AiModelsPage />} />
            <Route path="ai-providers" element={<AiProviderKeysPage />} />
            <Route path="ai-usage" element={<AiUsagePage />} />
            <Route path="categories" element={<CategoriesPage />} />
            <Route path="budgeting" element={<BudgetingPage />} />
            <Route path="imports/csv" element={<CsvImportPage />} />
            <Route path="skills" element={<SkillsPage />} />
            <Route path="memory" element={<MemoryManagerPage />} />
            <Route path="memory/dream" element={<DreamMemoryPage />} />
            <Route path="tools" element={<ToolPlaygroundPage />} />
            <Route path="archived-chats" element={<ArchivedChatsPage />} />
          </Route>
        </Route>
      </Route>
    </Routes>
  )
}

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AdminAuthProvider>
          <UserAuthProvider>
            <BetaFeedbackProvider>
              <UserDataCacheBoundary>
                <ChatStreamProvider>
                  <AppContent />
                </ChatStreamProvider>
              </UserDataCacheBoundary>
              <Toaster />
            </BetaFeedbackProvider>
          </UserAuthProvider>
        </AdminAuthProvider>
      </BrowserRouter>
      {!isLocalAppMode() && <Analytics beforeSend={beforeSendAnalyticsEvent} />}
    </QueryClientProvider>
  )
}

export default App
