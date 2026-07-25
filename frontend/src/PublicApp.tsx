import { Toaster } from '@/components/ui/sonner'
import { beforeSendAnalyticsEvent } from '@/lib/analytics'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Analytics } from '@vercel/analytics/react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { ArticlesPage } from './pages/ArticlesPage'
import { BudgetPage } from './pages/BudgetPage'
import { ResearchPage } from './pages/ResearchPage'
import { LandingPage } from './pages/landing'
import { PrivacyNoticePage } from './pages/legal/PrivacyNoticePage'
import { PrivacyRequestPage } from './pages/legal/PrivacyRequestPage'

const publicQueryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 1000 * 60 * 5,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})

export function PublicSiteRoutes() {
  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route path="/articles" element={<ArticlesPage />} />
      <Route path="/research" element={<ResearchPage />} />
      <Route path="/budget" element={<BudgetPage />} />
      <Route path="/privacy" element={<PrivacyNoticePage />} />
      <Route path="/privacy-request" element={<PrivacyRequestPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

function PublicApp() {
  return (
    <QueryClientProvider client={publicQueryClient}>
      <BrowserRouter>
        <PublicSiteRoutes />
      </BrowserRouter>
      <Toaster />
      <Analytics beforeSend={beforeSendAnalyticsEvent} />
    </QueryClientProvider>
  )
}

export default PublicApp
