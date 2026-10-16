import { useSidebarPreferences } from '@/components/layout/useSidebarPreferences'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import { cn } from '@/lib/utils'
import { StarIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { motion } from 'motion/react'

export function AccountFavoriteButton({
  accountId,
  size = 'default',
}: {
  accountId: string
  size?: 'default' | 'sm'
}) {
  const { me } = useUserAuth()
  const [preferences, updatePreferences] = useSidebarPreferences(me?.id)
  const reducedMotion = usePrefersReducedMotion()
  const favorite = preferences.favoriteAccountIds.includes(accountId)
  const label = favorite ? 'Remove account from favorites' : 'Add account to favorites'

  return (
    <motion.button
      type="button"
      aria-label={label}
      aria-pressed={favorite}
      title={label}
      disabled={!me?.id}
      className={cn(
        'flex shrink-0 items-center justify-center rounded-full text-[#f2d88a] outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-40',
        size === 'sm' ? 'size-6' : 'size-8'
      )}
      whileHover={reducedMotion ? undefined : { scale: 1.08 }}
      whileTap={reducedMotion ? undefined : { scale: 0.82 }}
      transition={{ type: 'spring', stiffness: 480, damping: 20 }}
      onClick={() =>
        updatePreferences((current) => ({
          favoriteAccountIds: current.favoriteAccountIds.includes(accountId)
            ? current.favoriteAccountIds.filter((id) => id !== accountId)
            : [...current.favoriteAccountIds, accountId],
        }))
      }
    >
      <motion.span
        className="flex"
        initial={false}
        animate={
          reducedMotion
            ? { scale: 1, rotate: 0 }
            : {
                scale: favorite ? [1, 1.22, 1] : 1,
                rotate: favorite ? [0, -12, 8, 0] : 0,
              }
        }
        transition={{ duration: reducedMotion ? 0 : 0.32, ease: 'easeOut' }}
      >
        <HugeiconsIcon
          icon={StarIcon}
          size={size === 'sm' ? 14 : 20}
          strokeWidth={1.7}
          fill={favorite ? 'currentColor' : 'none'}
          aria-hidden
        />
      </motion.span>
    </motion.button>
  )
}
