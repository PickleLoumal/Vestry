import { RequireAdmin } from '@/components/admin/RequireAdmin'
import { Toaster } from '@/components/ui/sonner'
import { AdminAuthProvider } from '@/contexts/AdminAuthContext'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { AppLayout } from './components/layout/AppLayout'
import { useMarketData } from './hooks'
import {
  AccountDetailPage,
  AccountsPage,
  BloombergQuantPage,
  BudgetingPage,
  CategoriesPage,
  ChangelogPage,
  ChatPage,
  InstallmentsPage,
  LandingPage,
  MemoryManagerPage,
  QuantPage,
  RuntimeInspectorPage,
  SavingsPage,
  SkillsPage,
  SubscriptionDetailPage,
  SubscriptionsPage,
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
      <Route path="/" element={<LandingPage />} />
      <Route
        path="/quant/bloomberg"
        element={<BloombergQuantPage marketData={marketData} marketLoading={marketLoading} />}
      />
      <Route element={<AppLayout marketData={marketData} marketLoading={marketLoading} />}>
        <Route path="/quant" element={<QuantPage />} />
        <Route path="/transactions" element={<TransactionsPage />} />
        <Route path="/savings" element={<SavingsPage />} />
        <Route path="/chat" element={<ChatPage />} />
        <Route path="/chat/runtime-inspector" element={<RuntimeInspectorPage />} />
        <Route path="/changelog" element={<ChangelogPage />} />
        <Route path="/accounts" element={<AccountsPage />} />
        <Route path="/accounts/:id" element={<AccountDetailPage />} />
        <Route path="/budgeting" element={<BudgetingPage />} />
        <Route path="/categories" element={<CategoriesPage />} />
        <Route path="/skills" element={<SkillsPage />} />
        <Route path="/installments" element={<InstallmentsPage />} />
        <Route path="/subscriptions" element={<SubscriptionsPage />} />
        <Route path="/subscriptions/:id" element={<SubscriptionDetailPage />} />
        <Route
          path="/memory"
          element={
            <RequireAdmin
              requireFlag="curated_enabled"
              loginTitle="Sign in to manage memory"
              loginDescription="Curated memory is operator-only. Enter your Vestry admin token to continue."
            >
              <MemoryManagerPage />
            </RequireAdmin>
          }
        />
      </Route>
    </Routes>
  )
}

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AdminAuthProvider>
          <AppContent />
          <Toaster />
        </AdminAuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  )
}

export default App
