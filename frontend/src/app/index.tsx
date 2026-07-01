/**
 * App Layer - Application Entry Point
 *
 * Global configuration, providers, and routing setup.
 * This is the top-level FSD layer.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { BudgetPage, ChatPage, GoalsPage, ResearchPage, SavingsPage } from '../pages'
import { TransactionsPage } from '../pages/TransactionsPage'
import { LandingPage } from '../pages/landing'
import { QuantPage } from '../pages/quant'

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

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/budget" element={<BudgetPage />} />
          <Route path="/research" element={<ResearchPage />} />
          <Route path="/quant" element={<QuantPage />} />
          <Route path="/transactions" element={<TransactionsPage />} />
          <Route path="/savings" element={<SavingsPage />} />
          <Route path="/goals" element={<GoalsPage />} />
          <Route path="/chat" element={<ChatDemoPage />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  )
}

// Re-export for backwards compatibility
function ChatDemoPage() {
  return <ChatPage />
}
