import type { Meta, StoryObj } from '@storybook/react-vite'

import { VestryIcon } from './VestryIcon'
import type { VestryIconMode } from './vestryIconCatalog'

const modes: VestryIconMode[] = ['automatic', 'monochrome', 'hierarchical', 'palette', 'multicolor']
const appearances = ['light', 'dark'] as const
const sizes = [16, 20, 24, 32, 48, 96]

const meta = {
  title: 'Icons/Plugins',
  component: VestryIcon,
  parameters: {
    layout: 'centered',
    docs: {
      description: {
        component:
          'The selected four-module plugin icon. Artwork previews preserve the authored colors and weight; Interface usage follows the existing monochrome interface contract.',
      },
    },
  },
  args: {
    name: 'ui_plugins',
    label: 'Plugins',
    usage: 'category',
    mode: 'multicolor',
    appearance: 'light',
    size: 96,
    respectPreference: false,
  },
  argTypes: {
    name: { control: false },
    label: { control: 'text' },
    usage: { control: 'select', options: ['category', 'interface'] },
    mode: { control: 'select', options: modes },
    appearance: { control: 'inline-radio', options: appearances },
    size: { control: { type: 'range', min: 16, max: 128, step: 1 } },
    respectPreference: { control: false },
  },
} satisfies Meta<typeof VestryIcon>

export default meta

type Story = StoryObj<typeof meta>

export const Selected: Story = {}

export const Sizes: Story = {
  render: (args) => (
    <div className="flex flex-wrap items-end gap-8">
      {sizes.map((size) => (
        <div key={size} className="flex flex-col items-center gap-3">
          <VestryIcon {...args} size={size} />
          <span className="text-xs text-muted-foreground">{size}px</span>
        </div>
      ))}
    </div>
  ),
}

export const ModesAndAppearances: Story = {
  render: (args) => (
    <div className="flex flex-wrap gap-6">
      {appearances.map((appearance) => (
        <section
          key={appearance}
          aria-label={`${appearance} appearance`}
          style={{
            background: appearance === 'dark' ? '#17191b' : '#ffffff',
            color: appearance === 'dark' ? '#f0eeea' : '#353432',
          }}
          className="flex flex-col gap-6 rounded-xl p-6"
        >
          <h2 className="text-sm font-medium capitalize">{appearance}</h2>
          <div className="grid grid-cols-5 gap-6">
            {modes.map((mode) => (
              <div key={mode} className="flex flex-col items-center gap-3">
                <VestryIcon {...args} appearance={appearance} mode={mode} size={48} />
                <span className="text-xs capitalize">{mode}</span>
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  ),
}

export const Interface: Story = {
  args: { usage: 'interface', size: 20 },
  render: (args) => (
    <div className="flex items-center gap-2 text-foreground">
      <VestryIcon {...args} label={undefined} />
      <span className="text-sm">Plugins</span>
    </div>
  ),
}

export const Edition62Comparison: Story = {
  render: (args) => (
    <div className="flex flex-wrap items-center gap-8">
      {(['ui_data_control', 'ui_keys', 'ui_skills_procedure', 'ui_plugins'] as const).map(
        (name) => (
          <div key={name} className="flex flex-col items-center gap-3">
            <VestryIcon {...args} name={name} label={name} size={48} />
            <span className="text-xs text-muted-foreground">{name}</span>
          </div>
        )
      )}
    </div>
  ),
}
