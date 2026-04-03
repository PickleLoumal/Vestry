import { customFetch } from '@/shared/api'
import { useEffect, useState } from 'react'

export interface EnvContext {
  date: string
  time: string
  city: string | null
  timezone: string | null
  temperature: number | null
  weatherCode: string | null // "clear" | "rain" | "snow" | ...
}

const STORAGE_KEY = 'vestry_env_ctx_v2'
const REFRESH_INTERVAL = 60_000 // 1 minute

// ── Date/time helpers (client-side, always available) ─────────────────────

function formatDate(): string {
  const now = new Date()
  return now
    .toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })
    .toLowerCase()
}

function formatTime(): string {
  const now = new Date()
  return now.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', hour12: false })
}

// ── Hook ──────────────────────────────────────────────────────────────────

export function useEnvironmentContext(): EnvContext {
  const [ctx, setCtx] = useState<EnvContext>({
    date: formatDate(),
    time: formatTime(),
    city: null,
    timezone: null,
    temperature: null,
    weatherCode: null,
  })

  // Tick date/time every minute
  useEffect(() => {
    const tick = () => {
      setCtx((prev) => ({ ...prev, date: formatDate(), time: formatTime() }))
    }
    const id = setInterval(tick, REFRESH_INTERVAL)
    return () => clearInterval(id)
  }, [])

  // Fetch geo + weather from backend (once per tab session)
  useEffect(() => {
    let cancelled = false

    const apply = (data: {
      city: string | null
      timezone: string | null
      temperature: number | null
      weather: string | null
    }) => {
      if (cancelled) return
      setCtx((prev) => ({
        ...prev,
        city: data.city,
        timezone: data.timezone?.toLowerCase() ?? null,
        temperature: data.temperature != null ? Math.round(data.temperature) : null,
        weatherCode: data.weather ?? null,
      }))
    }

    const load = async () => {
      // Try sessionStorage first (skip if data is all nulls)
      try {
        const cached = sessionStorage.getItem(STORAGE_KEY)
        if (cached) {
          const parsed = JSON.parse(cached)
          if (parsed.city || parsed.weather) {
            apply(parsed)
            return
          }
          sessionStorage.removeItem(STORAGE_KEY)
        }
      } catch {
        // sessionStorage unavailable
      }

      try {
        const data = await customFetch<{
          city: string | null
          timezone: string | null
          temperature: number | null
          weather: string | null
        }>('/context/environment')

        if (data.city || data.weather) {
          try {
            sessionStorage.setItem(STORAGE_KEY, JSON.stringify(data))
          } catch {
            /* */
          }
        }

        apply(data)
      } catch {
        // Backend unreachable — date/time still work
      }
    }

    void load()
    return () => {
      cancelled = true
    }
  }, [])

  return ctx
}
