import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Routes, Route, useLocation } from 'react-router-dom'
import {
  LandingPage,
  QuantPage,
  ChatPage,
  RuntimeInspectorPage,
  TransactionsPage,
  SavingsPage,
  ChangelogPage,
  LedgerSettingsPage,
  InstallmentsPage,
  SubscriptionsPage,
} from './pages'
import { GlobalNav } from './components/ui/GlobalNav'
import { useMarketData } from './hooks'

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
  const { pathname } = useLocation()
  const isLanding = pathname === '/'

  return (
    <>
      {!isLanding && <GlobalNav marketData={marketData} marketLoading={marketLoading} />}
      {/* Each page handles its own top padding to avoid background color mismatch */}
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/quant" element={<QuantPage />} />
        <Route path="/transactions" element={<TransactionsPage />} />
        <Route path="/savings" element={<SavingsPage />} />
        <Route path="/chat" element={<ChatPage />} />
        <Route path="/chat/runtime-inspector" element={<RuntimeInspectorPage />} />
        <Route path="/changelog" element={<ChangelogPage />} />
        <Route path="/settings/ledger" element={<LedgerSettingsPage />} />
        <Route path="/installments" element={<InstallmentsPage />} />
        <Route path="/subscriptions" element={<SubscriptionsPage />} />
      </Routes>
    </>
  )
}

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AppContent />
      </BrowserRouter>
    </QueryClientProvider>
  )
}

export default App
