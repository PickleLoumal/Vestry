import { RequireUser } from '@/components/auth/RequireUser'
import { UserDataCacheBoundary } from '@/components/auth/UserDataCacheBoundary'
import { ChatStreamProvider } from '@/components/chat/ChatStreamProvider'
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
import { useMarketData } from './hooks'
import {
  AccountDetailPage,
  AccountsPage,
  ArticlesPage,
  AutomationDetailPage,
  AutomationsPage,
  BloombergQuantPage,
  BudgetPage,
  BudgetingPage,
  CategoriesPage,
  ChangelogPage,
  ChatPage,
  ChatSessionHistoryPage,
  CsvImportPage,
  DreamMemoryPage,
  GoalsPage,
  InstallmentsPage,
  LandingPage,
  LoginPage,
  MemoryManagerPage,
  ProfilePage,
  QuantPage,
  ResearchPage,
  SavingsPage,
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
            <Route path="/imports/csv" element={<CsvImportPage />} />
            <Route path="/savings" element={<SavingsPage />} />
            <Route path="/goals" element={<GoalsPage />} />
            <Route path="/chat" element={<ChatPage />} />
            <Route path="/chat/history" element={<ChatSessionHistoryPage />} />
            <Route path="/automations" element={<AutomationsPage />} />
            <Route path="/automations/:id" element={<AutomationDetailPage />} />
            <Route path="/changelog" element={<ChangelogPage />} />
            <Route path="/accounts" element={<AccountsPage />} />
            <Route path="/accounts/:id" element={<AccountDetailPage />} />
            <Route path="/budgeting" element={<BudgetingPage />} />
            <Route path="/categories" element={<CategoriesPage />} />
            <Route path="/profile" element={<ProfilePage />} />
            <Route path="/skills" element={<SkillsPage />} />
            <Route path="/tools" element={<ToolPlaygroundPage />} />
            <Route path="/installments" element={<InstallmentsPage />} />
            <Route path="/subscriptions" element={<SubscriptionsPage />} />
            <Route path="/subscriptions/:id" element={<SubscriptionDetailPage />} />
            <Route path="/memory" element={<MemoryManagerPage />} />
            <Route path="/memory/dream" element={<DreamMemoryPage />} />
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
            <UserDataCacheBoundary>
              <ChatStreamProvider>
                <AppContent />
              </ChatStreamProvider>
            </UserDataCacheBoundary>
            <Toaster />
          </UserAuthProvider>
        </AdminAuthProvider>
      </BrowserRouter>
      {!isLocalAppMode() && <Analytics beforeSend={beforeSendAnalyticsEvent} />}
    </QueryClientProvider>
  )
}

export default App
