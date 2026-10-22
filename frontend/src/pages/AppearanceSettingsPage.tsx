import { fontOptions, weightOptions, setTypography, useTypography } from '@/components/settings/typographyPreferences'
import { setIconStyle, useIconStyle } from '@/components/icons/iconStylePreference'
import { SETTINGS_PAGES, SETTINGS_FIELDS as fields } from '@/components/layout/settingsNavigation'
import { SettingsPage, SettingsRow } from '@/components/settings/SettingsPage'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import { GROUPED_FORM_DIVIDER_CLASS, GROUPED_FORM_SURFACE_CLASS } from '@/components/ui/grouped-form-surface'
import { VestrySelection } from '@/components/ui/vestry-selection-menu'
import { useTheme } from 'next-themes'

const groupClass = `${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS}`

export function AppearanceSettingsPage() {
  const iconStyle = useIconStyle()
  const typography = useTypography()
  const { theme = 'system', setTheme } = useTheme()
  return <SettingsPage title={SETTINGS_PAGES.appearance.text}>
      <section className="space-y-3">
        <SettingsSectionTitle>Appearance</SettingsSectionTitle>
        <div className={groupClass}>
          <SettingsRow id={fields.appearance.id}>
            <SettingsRowTitle>{fields.appearance.text}</SettingsRowTitle>
            <VestrySelection
              value={theme}
              onValueChange={setTheme}
              ariaLabel={fields.appearance.text}
              options={[
                { value: 'light', label: 'Light' },
                { value: 'dark', label: 'Dark' },
                { value: 'system', label: 'System' },
              ]}
              triggerClassName="h-8 w-36 shrink-0 rounded-[9px] px-2.5"
            />
          </SettingsRow>
          <SettingsRow id={fields.iconStyle.id}>
            <SettingsRowTitle>{fields.iconStyle.text}</SettingsRowTitle>
            <VestrySelection
              value={iconStyle}
              onValueChange={(value) => setIconStyle(value === 'classic' ? 'classic' : 'vestry')}
              ariaLabel={fields.iconStyle.text}
              options={[
                { value: 'vestry', label: 'Vestry' },
                { value: 'classic', label: 'Classic' },
              ]}
              triggerClassName="h-8 w-36 shrink-0 rounded-[9px] px-2.5"
            />
          </SettingsRow>
          <SettingsRow id={fields.font.id}>
            <SettingsRowTitle>{fields.font.text}</SettingsRowTitle>
            <VestrySelection
              value={typography.font}
              onValueChange={(font) => setTypography({ font: font === 'rounded' ? 'rounded' : 'inter' })}
              ariaLabel={fields.font.text}
              options={[...fontOptions]}
              triggerClassName="h-8 w-44 shrink-0 rounded-[9px] px-2.5"
            />
          </SettingsRow>
          <SettingsRow id={fields.fontWeight.id}>
            <SettingsRowTitle>{fields.fontWeight.text}</SettingsRowTitle>
            <VestrySelection
              value={typography.weight}
              onValueChange={(weight) => setTypography({ weight })}
              ariaLabel={fields.fontWeight.text}
              options={[...weightOptions]}
              triggerClassName="h-8 w-44 shrink-0 rounded-[9px] px-2.5"
            />
          </SettingsRow>
        </div>
      </section>
  </SettingsPage>
}
