import { customFetch } from '@/shared/api'
import type { MarketDataResponse } from '@/shared/api/generated/model'
import { useEffect, useRef, useState } from 'react'

const REFRESH_INTERVAL_MS = 60000 // 60 seconds

export function useMarketData() {
  const [marketData, setMarketData] = useState<MarketDataResponse | null>(null)
  const [marketLoading, setMarketLoading] = useState(true)
  const isInitialFetch = useRef(true)

  useEffect(() => {
    const fetchMarketData = async () => {
      // Only show loading on initial fetch
      if (isInitialFetch.current) {
        setMarketLoading(true)
      }

      try {
        const data = await customFetch<MarketDataResponse>('/market/dashboard')

        // Validate data structure
        if (
          data &&
          Array.isArray(data.fx_rates) &&
          Array.isArray(data.indices) &&
          Array.isArray(data.crypto)
        ) {
          setMarketData(data)
        } else {
          console.error('Invalid market data structure:', data)
        }
      } catch (error) {
        console.error('Market data fetch failed:', error)
      } finally {
        if (isInitialFetch.current) {
          setMarketLoading(false)
          isInitialFetch.current = false
        }
      }
    }

    fetchMarketData()

    // Refresh market data periodically
    const interval = setInterval(fetchMarketData, REFRESH_INTERVAL_MS)
    return () => clearInterval(interval)
  }, [])

  return { marketData, marketLoading }
}
