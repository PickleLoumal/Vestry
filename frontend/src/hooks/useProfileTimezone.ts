import { useUserAuth } from '@/contexts/UserAuthContext'

/** Actor profile IANA timezone — the only client-side business-time source. */
export function useProfileTimezone(): string {
  const { me } = useUserAuth()
  const timezone = me?.timezone?.trim()
  if (!timezone) throw new Error('Authenticated user profile is missing a timezone')
  return timezone
}
