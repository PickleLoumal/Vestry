import { useUserAuth } from '@/contexts/UserAuthContext'
import { DEFAULT_PROFILE_TIMEZONE } from '@/hooks/useLocalDateKey'

/** Actor profile IANA timezone for calendar "today" (falls back to default). */
export function useProfileTimezone(): string {
  const { me } = useUserAuth()
  return me?.timezone?.trim() || DEFAULT_PROFILE_TIMEZONE
}
