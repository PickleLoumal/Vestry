import type { Meta, StoryObj } from '@storybook/react-vite'

import { ChatGPTMigrationAnnouncement } from './ChatGPTMigrationAnnouncement'

const meta = {
  title: 'Codex/ChatGPT migration announcement',
  component: ChatGPTMigrationAnnouncement,
  parameters: {
    layout: 'fullscreen',
  },
  args: {
    reduceMotion: false,
  },
  render: (args) => (
    <main className="min-h-screen bg-white">
      <ChatGPTMigrationAnnouncement className="h-[720px] w-full border-0" {...args} />
    </main>
  ),
} satisfies Meta<typeof ChatGPTMigrationAnnouncement>

export default meta
type Story = StoryObj<typeof meta>

export const Default: Story = {}

export const ReducedMotion: Story = {
  args: {
    reduceMotion: true,
  },
}
