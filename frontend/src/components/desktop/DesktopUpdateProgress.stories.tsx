import type { Meta, StoryObj } from '@storybook/react-vite'

import { DesktopUpdateProgressView } from './DesktopUpdateProgress'

const meta = {
  title: 'Desktop/Update progress',
  component: DesktopUpdateProgressView,
  parameters: {
    layout: 'fullscreen',
  },
  decorators: [
    (Story) => (
      <div className="min-h-screen bg-[#f7f7f7] text-zinc-950">
        <div className="flex min-h-screen">
          <aside className="w-60 border-r border-zinc-200/80 bg-[#f2f2f2] px-4 pt-16">
            <div className="mb-8 h-5 w-20 rounded bg-zinc-300/70" />
            <div className="space-y-3">
              <div className="h-8 rounded-lg bg-zinc-200/90" />
              <div className="h-8 rounded-lg bg-zinc-200/45" />
              <div className="h-8 rounded-lg bg-zinc-200/45" />
            </div>
          </aside>
          <main className="flex-1 px-12 pt-20">
            <div className="h-7 w-44 rounded bg-zinc-300/70" />
            <div className="mt-8 grid max-w-4xl grid-cols-3 gap-4">
              <div className="h-28 rounded-2xl border border-zinc-200 bg-white" />
              <div className="h-28 rounded-2xl border border-zinc-200 bg-white" />
              <div className="h-28 rounded-2xl border border-zinc-200 bg-white" />
            </div>
            <div className="mt-5 h-72 max-w-4xl rounded-2xl border border-zinc-200 bg-white" />
          </main>
        </div>
        <Story />
      </div>
    ),
  ],
} satisfies Meta<typeof DesktopUpdateProgressView>

export default meta

type Story = StoryObj<typeof meta>

export const Downloading: Story = {
  args: {
    status: {
      phase: 'downloading',
      sequence: 3,
      version: '0.1.66',
      percent: 61,
      transferred: 61_000_000,
      total: 100_000_000,
      bytesPerSecond: 8_000_000,
    },
  },
}
