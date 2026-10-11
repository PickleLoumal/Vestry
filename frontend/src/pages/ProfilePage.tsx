import { SETTINGS_PAGES, SETTINGS_FIELDS as fields } from '@/components/layout/settingsNavigation'
import { BookkeepingActivity } from '@/components/settings/BookkeepingActivity'
import { SettingsPage, SettingsRow } from '@/components/settings/SettingsPage'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  GROUPED_FORM_DIVIDER_CLASS,
  GROUPED_FORM_SURFACE_CLASS,
} from '@/components/ui/grouped-form-surface'
import { toastIcons } from '@/components/ui/toast-icons'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { UserApiError } from '@/lib/userClient'
import { useGSAP } from '@gsap/react'
import { PencilEdit02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import gsap from 'gsap'
import { type ChangeEvent, type FormEvent, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'

gsap.registerPlugin(useGSAP)

function useProfileMotion(rootRef: { current: HTMLDivElement | null }) {
  useGSAP(() => {
    const root = rootRef.current
    if (!root) return
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return

    const mm = gsap.matchMedia()

    mm.add(
      { reduceMotion: '(prefers-reduced-motion: reduce)' },
      (context) => {
        if (context.conditions?.reduceMotion) return

        const header = root.querySelector<HTMLElement>('[data-profile-header]')
        const cards = gsap.utils.toArray<HTMLElement>('[data-profile-card]', root)
        const targets = [header, ...cards].filter((target): target is HTMLElement =>
          Boolean(target)
        )

        const tl = gsap.timeline({ defaults: { ease: 'power2.out' } })

        tl.from(targets, {
          autoAlpha: 0,
          y: 14,
          scale: 0.99,
          duration: 0.46,
          stagger: 0.07,
          clearProps: 'all',
        })

        return () => tl.kill()
      },
      root
    )

    return () => mm.revert()
  }, [])
}

function AvatarPreview({
  avatarUrl,
  displayName,
  username,
  disabled,
  onEdit,
}: {
  avatarUrl: string
  displayName: string
  username: string
  disabled: boolean
  onEdit: () => void
}) {
  const [failedAvatarUrl, setFailedAvatarUrl] = useState<string | null>(null)
  const avatarPreviewUrl = avatarUrl.trim()
  const avatarLoadFailed = avatarPreviewUrl !== '' && failedAvatarUrl === avatarPreviewUrl
  const avatarInitial = (displayName || username || 'U').trim().slice(0, 1).toUpperCase()
  const label = displayName || username || 'Your profile'

  return (
    <div className="group relative size-32 rounded-full">
      <div className="flex size-32 shrink-0 items-center justify-center overflow-hidden rounded-full border border-border bg-surface-soft text-3xl font-semibold text-muted-foreground transition-[filter] duration-200 group-hover:blur-[2px] group-focus-within:blur-[2px]">
        {avatarPreviewUrl && !avatarLoadFailed ? (
          <img
            src={avatarPreviewUrl}
            alt={label === 'Your profile' ? 'Profile avatar' : `${label} avatar`}
            className="size-full object-cover"
            onError={() => setFailedAvatarUrl(avatarPreviewUrl)}
          />
        ) : (
          <span aria-hidden>{avatarInitial}</span>
        )}
      </div>
      <button
        type="button"
        aria-label={disabled ? 'Uploading profile photo' : 'Change profile photo'}
        disabled={disabled}
        onClick={onEdit}
        className="absolute inset-0 flex items-center justify-center rounded-full bg-zinc-950/0 text-white opacity-0 transition-[background-color,opacity] duration-200 group-hover:bg-zinc-950/15 group-hover:opacity-100 focus-visible:bg-zinc-950/15 focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white disabled:cursor-wait"
      >
        <HugeiconsIcon
          icon={PencilEdit02Icon}
          size={24}
          strokeWidth={1.9}
          className="drop-shadow-[0_1px_2px_rgba(0,0,0,0.75)]"
          aria-hidden
        />
      </button>
    </div>
  )
}

export function ProfilePage() {
  const { me, updateProfile, uploadAvatar } = useUserAuth()
  const profileRootRef = useRef<HTMLDivElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [username, setUsername] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [avatarUrl, setAvatarUrl] = useState('')
  const [saving, setSaving] = useState(false)
  const [uploadingAvatar, setUploadingAvatar] = useState(false)
  const [error, setError] = useState<string | null>(null)
  useProfileMotion(profileRootRef)
  useEffect(() => {
    setUsername(me?.username ?? '')
    setDisplayName(me?.displayName ?? '')
    setAvatarUrl(me?.avatarUrl ?? '')
  }, [me?.username, me?.displayName, me?.avatarUrl])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setError(null)
    try {
      await updateProfile({
        username,
        displayName: displayName || null,
        avatarUrl: avatarUrl || null,
      })
      toast.success('Profile updated', { icon: toastIcons.edit })
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not update profile')
    } finally {
      setSaving(false)
    }
  }

  async function handleAvatarSelected(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    setError(null)
    setUploadingAvatar(true)
    try {
      const data = await uploadAvatar(file)
      setAvatarUrl(data.avatarUrl ?? '')
      toast.success('Photo uploaded', { icon: toastIcons.upload })
    } catch (caught) {
      setError(
        caught instanceof UserApiError || caught instanceof Error ? caught.message : 'Upload failed'
      )
    } finally {
      setUploadingAvatar(false)
    }
  }

  const changed =
    username !== (me?.username ?? '') ||
    displayName !== (me?.displayName ?? '') ||
    avatarUrl !== (me?.avatarUrl ?? '')
  return (
    <div ref={profileRootRef} className="flex min-h-0 flex-1 flex-col">
      <form onSubmit={(event) => void handleSubmit(event)} className="flex min-h-0 flex-1 flex-col">
        <SettingsPage
          title={SETTINGS_PAGES.profile.text}
          footer={
            <Button
              type="submit"
              size="sm"
              disabled={!changed || !username.trim() || saving || uploadingAvatar}
            >
              {saving ? 'Saving…' : 'Save changes'}
            </Button>
          }
        >
          <section data-profile-card className="flex flex-col items-center gap-8">
            <div id={fields.avatar.id} className="settings-target">
              <input
                ref={fileInputRef}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                className="sr-only"
                aria-label="Choose profile photo"
                onChange={handleAvatarSelected}
              />
              <AvatarPreview
                avatarUrl={avatarUrl}
                displayName={displayName}
                username={username}
                disabled={uploadingAvatar || saving}
                onEdit={() => fileInputRef.current?.click()}
              />
            </div>
            <div className={`${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS} w-full`}>
              <SettingsRow id={fields.name.id}>
                <label htmlFor="profile-display-name">{fields.name.text}</label>
                <Input
                  id="profile-display-name"
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  maxLength={120}
                  placeholder="Optional"
                  className="h-8 w-full rounded-[9px] px-2.5 text-right text-[13px] sm:w-60 md:text-[13px]"
                />
              </SettingsRow>
              <SettingsRow id={fields.username.id}>
                <label htmlFor="profile-username">{fields.username.text}</label>
                <div className="relative w-full sm:w-60">
                  <span
                    aria-hidden
                    className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[13px] text-subtle"
                  >
                    @
                  </span>
                  <Input
                    id="profile-username"
                    value={username}
                    onChange={(event) => setUsername(event.target.value)}
                    required
                    minLength={1}
                    maxLength={80}
                    className="h-8 w-full rounded-[9px] pl-7 pr-2.5 text-right text-[13px] md:text-[13px]"
                  />
                </div>
              </SettingsRow>
            </div>
            {error && (
              <p role="alert" className="w-full text-sm text-destructive">
                {error}
              </p>
            )}
          </section>
          <BookkeepingActivity />
        </SettingsPage>
      </form>
    </div>
  )
}
