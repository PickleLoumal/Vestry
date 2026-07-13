import { VestryLogo } from '@/components/brand/VestryLogo'
import { LockIcon, Navigation03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ONBOARDING_LOCALES, onboardingCopy } from './localization'
import type { OnboardingDraft, OnboardingLocale, OnboardingState } from './types'

const asRecord = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}

const textValue = (value: unknown) =>
  typeof value === 'string' || typeof value === 'number' ? String(value) : ''

const humanizePreferenceValue = (value: unknown) =>
  textValue(value)
    .replace(/[_-]+/g, ' ')
    .replace(/\b[a-z]/g, (character) => character.toUpperCase())

const languageDisplayValue = (value: unknown) => {
  const languageCode = textValue(value)
  return (
    ONBOARDING_LOCALES.find((language) => language.value === languageCode)?.label ??
    humanizePreferenceValue(languageCode)
  )
}

const ACTIVE_FIELD_ANCHOR_PX = 24

function profileFieldValues(profile: Record<string, unknown>): Record<string, string> {
  const about = asRecord(profile.about_me)
  const preferences = asRecord(profile.preferences)
  const goals = Array.isArray(profile.goals) ? profile.goals.map(asRecord) : []
  const values: Record<string, string> = {
    'about_me.preferred_name': textValue(about.preferred_name),
    'about_me.age': textValue(about.age),
    'about_me.gender': textValue(about.gender),
    'about_me.occupation': textValue(about.occupation),
    'preferences.language': textValue(preferences.language),
    'preferences.tone': textValue(preferences.tone),
    'preferences.explanation_depth': textValue(preferences.explanation_depth),
    'preferences.risk_posture': textValue(preferences.risk_posture),
  }

  goals.forEach((goal, index) => {
    const metric = asRecord(goal.primary_metric)
    values[`goals.${index}.title`] = textValue(goal.title)
    values[`goals.${index}.primary_metric.target_value`] = textValue(metric.target_value)
    values[`goals.${index}.primary_metric.unit`] = textValue(metric.unit)
    values[`goals.${index}.target_date`] = textValue(goal.target_date)
  })

  return values
}

function changedProfileField(
  previousValues: Record<string, string>,
  nextValues: Record<string, string>
): string | null {
  return (
    Object.keys(nextValues).find((fieldKey) => previousValues[fieldKey] !== nextValues[fieldKey]) ??
    null
  )
}

function profileFieldElement(scroller: HTMLElement, fieldKey: string | null): HTMLElement | null {
  if (!fieldKey) return null
  return (
    Array.from(scroller.querySelectorAll<HTMLElement>('[data-profile-field]')).find(
      (candidate) => candidate.dataset.profileField === fieldKey
    ) ?? null
  )
}

function scrollToProfileAnchor(scroller: HTMLElement, target: HTMLElement) {
  const scrollerRect = scroller.getBoundingClientRect()
  const targetRect = target.getBoundingClientRect()
  const measuredTop = targetRect.top - scrollerRect.top + scroller.scrollTop
  const relativeTop = measuredTop || target.offsetTop
  const targetTop = Math.max(0, relativeTop - ACTIVE_FIELD_ANCHOR_PX)
  if (typeof scroller.scrollTo === 'function') {
    scroller.scrollTo({ top: targetTop, behavior: 'smooth' })
    return
  }
  scroller.scrollTop = targetTop
}

function AnimatedValue({
  value,
  empty,
  order = 0,
  label,
  current,
  id,
}: { value: unknown; empty: string; order?: number; label: string; current: boolean; id: string }) {
  const target = textValue(value)
  const [shown, setShown] = useState(target)
  const [fading, setFading] = useState(false)
  const previousTargetRef = useRef(target)

  useEffect(() => {
    if (target === previousTargetRef.current) return
    const previousTarget = previousTargetRef.current
    previousTargetRef.current = target
    let animationTimer: number | undefined
    let fadeTimer: number | undefined
    let interval: number | undefined
    const queueTimer = window.setTimeout(() => {
      setFading(true)
      fadeTimer = window.setTimeout(() => {
        setShown('')
        setFading(false)
        if (!target) return
        const numericTarget = typeof value === 'number' ? value : null
        const numericPrevious = Number(previousTarget)
        if (numericTarget !== null && Number.isFinite(numericPrevious)) {
          const startedAt = performance.now()
          interval = window.setInterval(() => {
            const progress = Math.min(1, (performance.now() - startedAt) / 360)
            const next = numericPrevious + (numericTarget - numericPrevious) * progress
            setShown(String(Number.isInteger(numericTarget) ? Math.round(next) : next.toFixed(2)))
            if (progress >= 1 && interval !== undefined) window.clearInterval(interval)
          }, 24)
          return
        }
        let index = 0
        animationTimer = window.setInterval(() => {
          index += 1
          setShown(target.slice(0, index))
          if (index >= target.length && animationTimer !== undefined) {
            window.clearInterval(animationTimer)
          }
        }, 22)
      }, 90)
    }, order * 180)
    return () => {
      window.clearTimeout(queueTimer)
      if (fadeTimer !== undefined) window.clearTimeout(fadeTimer)
      if (animationTimer !== undefined) window.clearInterval(animationTimer)
      if (interval !== undefined) window.clearInterval(interval)
    }
  }, [order, target, value])

  return (
    <input
      id={id}
      aria-label={label}
      readOnly
      value={shown || empty}
      data-current={current || undefined}
      className={`min-h-9 w-full min-w-0 cursor-default border-0 border-b border-zinc-200 bg-transparent px-0 text-[13px] font-medium leading-5 outline-none transition-[border-color,opacity] duration-300 data-[current=true]:border-zinc-700 ${shown ? 'text-zinc-900' : 'text-zinc-300'} ${fading ? 'opacity-0' : 'opacity-100'}`}
    />
  )
}

function Field({
  label,
  value,
  empty = '—',
  order,
  fieldKey,
  current,
}: {
  label: string
  value: unknown
  empty?: string
  order: number
  fieldKey: string
  current: boolean
}) {
  const inputId = `onboarding-profile-${fieldKey.replaceAll('.', '-')}`
  return (
    <div className="min-w-0" data-profile-field={fieldKey} data-current={current || undefined}>
      <label className="block" htmlFor={inputId}>
        <span className="mb-1.5 block text-[11px] font-medium leading-4 text-zinc-500">
          {label}
        </span>
        <AnimatedValue
          value={value}
          empty={empty}
          order={order}
          label={label}
          current={current}
          id={inputId}
        />
      </label>
    </div>
  )
}

function LockedSection({
  title,
  fields,
  label,
}: { title: string; fields: string[]; label: string }) {
  return (
    <fieldset className="px-6 py-6 opacity-35 transition-opacity duration-300">
      <legend className="sr-only">{title}</legend>
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-[12px] font-medium text-zinc-700">{title}</h3>
        <span className="inline-flex items-center gap-1 text-[10px] text-zinc-400">
          <HugeiconsIcon icon={LockIcon} size={11} strokeWidth={1.8} aria-hidden />
          {label}
        </span>
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {fields.map((field) => (
          <div key={field} className="min-w-0">
            <p className="mb-1.5 text-[11px] font-medium leading-4 text-zinc-500">{field}</p>
            <div className="h-9 border-b border-zinc-200" aria-label={field} aria-disabled="true" />
          </div>
        ))}
      </div>
    </fieldset>
  )
}

export function profileProgress(state: OnboardingState): number {
  const total = Object.values(state.sectionCompletion).reduce(
    (sum, completion) => sum + Math.max(0, Math.min(1, completion)),
    0
  )
  return Math.round((total / 6) * 100)
}

export function OnboardingProfileForm({
  state,
  locale,
  showCurrentControl = true,
  followUpdatesRequestKey = 0,
  pauseFollowRequestKey = 0,
  onFollowUpdatesChange,
}: {
  state: OnboardingState
  locale: OnboardingLocale
  showCurrentControl?: boolean
  followUpdatesRequestKey?: number
  pauseFollowRequestKey?: number
  onFollowUpdatesChange?: (following: boolean) => void
}) {
  const copy = onboardingCopy(locale)
  const profile = asRecord(
    state.steps.find((step) => step.step === 'profile_goals')?.draft as OnboardingDraft
  )
  const about = asRecord(profile.about_me)
  const preferences = asRecord(profile.preferences)
  const goals = Array.isArray(profile.goals) ? profile.goals.map(asRecord) : []
  const scrollRef = useRef<HTMLDivElement>(null)
  const latestChangedFieldRef = useRef<string | null>(null)
  const [followUpdates, setFollowUpdates] = useState(true)
  const [activeFieldKey, setActiveFieldKey] = useState<string | null>(null)
  const signature = useMemo(() => JSON.stringify(profile), [profile])
  const fieldValues = useMemo(() => profileFieldValues(profile), [profile])
  const previousFieldValuesRef = useRef(fieldValues)
  const activeSection = state.profileFocus === 'profile_ready' ? 'goals' : state.profileFocus

  const pauseFollowing = useCallback(() => {
    setFollowUpdates(false)
    onFollowUpdatesChange?.(false)
  }, [onFollowUpdatesChange])

  useEffect(() => {
    if (followUpdatesRequestKey <= 0) return
    setFollowUpdates(true)
    onFollowUpdatesChange?.(true)
  }, [followUpdatesRequestKey, onFollowUpdatesChange])

  useEffect(() => {
    if (pauseFollowRequestKey <= 0) return
    pauseFollowing()
  }, [pauseFollowRequestKey, pauseFollowing])

  useEffect(() => {
    const previousValues = previousFieldValuesRef.current
    const changedField = changedProfileField(previousValues, fieldValues)
    previousFieldValuesRef.current = fieldValues
    if (changedField) {
      latestChangedFieldRef.current = changedField
      setActiveFieldKey(changedField)
    }

    if (!followUpdates || !signature) return
    const scroller = scrollRef.current
    if (!scroller) return
    const fieldKey = changedField ?? latestChangedFieldRef.current
    const field = profileFieldElement(scroller, fieldKey)
    const section = scroller.querySelector<HTMLElement>(`[data-profile-section="${activeSection}"]`)
    const target = field ?? section
    if (!target) return
    scrollToProfileAnchor(scroller, target)
  }, [activeSection, fieldValues, followUpdates, signature])

  return (
    <form
      aria-label={copy.formTitle}
      className="flex h-full min-h-0 flex-col bg-white"
      onSubmit={(event) => event.preventDefault()}
    >
      <div className="flex shrink-0 items-start px-6 pb-5 pt-6">
        <span data-testid="onboarding-profile-logo" className="inline-flex">
          <VestryLogo
            className="size-8 overflow-visible rounded-[9px]"
            imageClassName="-translate-x-[8px]"
          />
        </span>
      </div>
      <div
        ref={scrollRef}
        data-profile-scroll-surface
        className="min-h-0 flex-1 overflow-y-auto overscroll-contain scrollbar-hide"
        onWheel={pauseFollowing}
        onTouchMove={pauseFollowing}
      >
        <fieldset
          data-profile-section="about_me"
          data-current={activeSection === 'about_me' || undefined}
          className="px-6 pb-6 opacity-35 transition-opacity duration-300 data-[current=true]:opacity-100"
        >
          <legend className="text-[12px] font-medium text-zinc-800">{copy.aboutMe}</legend>
          <dl className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Field
              label={copy.fields.preferredName}
              value={about.preferred_name}
              order={0}
              fieldKey="about_me.preferred_name"
              current={activeFieldKey === 'about_me.preferred_name'}
            />
            <Field
              label={copy.fields.age}
              value={about.age}
              empty={copy.optional}
              order={1}
              fieldKey="about_me.age"
              current={activeFieldKey === 'about_me.age'}
            />
            <Field
              label={copy.fields.gender}
              value={about.gender}
              empty={copy.optional}
              order={2}
              fieldKey="about_me.gender"
              current={activeFieldKey === 'about_me.gender'}
            />
            <Field
              label={copy.fields.occupation}
              value={about.occupation}
              empty={copy.optional}
              order={3}
              fieldKey="about_me.occupation"
              current={activeFieldKey === 'about_me.occupation'}
            />
          </dl>
        </fieldset>
        <fieldset
          data-profile-section="style"
          data-current={activeSection === 'style' || undefined}
          aria-labelledby="onboarding-style-heading"
          className="px-6 py-6 opacity-35 transition-opacity duration-300 data-[current=true]:opacity-100"
        >
          <h3 id="onboarding-style-heading" className="text-[12px] font-medium text-zinc-800">
            {copy.style}
          </h3>
          <dl className="mt-2 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Field
              label={copy.fields.language}
              value={languageDisplayValue(preferences.language)}
              order={4}
              fieldKey="preferences.language"
              current={activeFieldKey === 'preferences.language'}
            />
            <Field
              label={copy.fields.tone}
              value={humanizePreferenceValue(preferences.tone)}
              order={5}
              fieldKey="preferences.tone"
              current={activeFieldKey === 'preferences.tone'}
            />
            <Field
              label={copy.fields.depth}
              value={humanizePreferenceValue(preferences.explanation_depth)}
              order={6}
              fieldKey="preferences.explanation_depth"
              current={activeFieldKey === 'preferences.explanation_depth'}
            />
            <Field
              label={copy.fields.riskPosture}
              value={humanizePreferenceValue(preferences.risk_posture)}
              order={7}
              fieldKey="preferences.risk_posture"
              current={activeFieldKey === 'preferences.risk_posture'}
            />
          </dl>
        </fieldset>
        <fieldset
          data-profile-section="goals"
          data-current={activeSection === 'goals' || undefined}
          aria-labelledby="onboarding-goals-heading"
          className="px-6 py-6 opacity-35 transition-opacity duration-300 data-[current=true]:opacity-100"
        >
          <h3 id="onboarding-goals-heading" className="text-[12px] font-medium text-zinc-800">
            {copy.goals}
          </h3>
          <div className="mt-2 space-y-3">
            {(goals.length ? goals : [{}]).map((goal, index) => {
              const metric = asRecord(goal.primary_metric)
              return (
                <div
                  key={textValue(goal.draft_id) || `empty-goal-${index}`}
                  data-profile-goal={index}
                  className="border-t border-zinc-100 py-4 first:border-t-0 first:pt-0"
                >
                  <dl className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    <Field
                      label={copy.fields.goalTitle}
                      value={goal.title}
                      order={8 + index * 4}
                      fieldKey={`goals.${index}.title`}
                      current={activeFieldKey === `goals.${index}.title`}
                    />
                    <Field
                      label={copy.fields.goalAmount}
                      value={metric.target_value}
                      order={9 + index * 4}
                      fieldKey={`goals.${index}.primary_metric.target_value`}
                      current={activeFieldKey === `goals.${index}.primary_metric.target_value`}
                    />
                    <Field
                      label={copy.fields.currency}
                      value={metric.unit}
                      order={10 + index * 4}
                      fieldKey={`goals.${index}.primary_metric.unit`}
                      current={activeFieldKey === `goals.${index}.primary_metric.unit`}
                    />
                    <Field
                      label={copy.fields.targetDate}
                      value={goal.target_date}
                      order={11 + index * 4}
                      fieldKey={`goals.${index}.target_date`}
                      current={activeFieldKey === `goals.${index}.target_date`}
                    />
                  </dl>
                </div>
              )
            })}
          </div>
        </fieldset>
        <LockedSection title={copy.accounts} label={copy.locked} fields={copy.fields.accounts} />
        <LockedSection
          title={copy.categories}
          label={copy.locked}
          fields={copy.fields.categories}
        />
        <LockedSection title={copy.budget} label={copy.locked} fields={copy.fields.budget} />
      </div>
      {showCurrentControl && !followUpdates ? (
        <button
          type="button"
          className="m-3 inline-flex h-9 items-center justify-center gap-1.5 rounded-full border border-zinc-200 bg-white px-3 text-[11px] text-zinc-600 shadow-sm"
          onClick={() => {
            setFollowUpdates(true)
            onFollowUpdatesChange?.(true)
          }}
        >
          <HugeiconsIcon icon={Navigation03Icon} size={13} strokeWidth={1.8} aria-hidden />
          {copy.current}
        </button>
      ) : null}
    </form>
  )
}
