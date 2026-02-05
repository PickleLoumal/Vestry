import { useState, useEffect, useRef } from 'react'
import type { MarketDataResponse } from '@/shared/api/generated/model'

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
        const response = await fetch('http://127.0.0.1:8000/market/dashboard', {
          method: 'GET',
          headers: {
            'Authorization': 'Bearer dev-token'
          }
        })

        if (!response.ok) {
          throw new Error(`HTTP ${response.status}: ${response.statusText}`)
        }

        const data: MarketDataResponse = await response.json()

        // Validate data structure
        if (data && Array.isArray(data.fx_rates) && Array.isArray(data.indices) && Array.isArray(data.crypto)) {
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
