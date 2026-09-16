import previewBackgroundUrl from '@/assets/landing/citation-background.png'
import { Button } from '@/components/ui/Button'
import type { Meta, StoryObj } from '@storybook/react-vite'
import { useState } from 'react'
import { SiriWelcomeDialog } from './SiriWelcomeDialog'

function Preview({ buttonStyle }: { buttonStyle?: 'current' | 'transparent' }) {
  const [open, setOpen] = useState(true)
  return (
    <main
      style={{
        minHeight: '100vh',
        backgroundImage: `linear-gradient(rgb(0 0 0 / 28%), rgb(0 0 0 / 28%)), url("${previewBackgroundUrl}")`,
        backgroundSize: 'cover',
        backgroundPosition: 'center',
        padding: 32,
      }}
    >
      {!open && (
        <Button tone="light" onClick={() => setOpen(true)}>
          Open welcome
        </Button>
      )}
      <SiriWelcomeDialog open={open} onOpenChange={setOpen} buttonStyle={buttonStyle} />
    </main>
  )
}

const meta = {
  title: 'Welcome/iOS 17 Siri',
  component: SiriWelcomeDialog,
  parameters: { layout: 'fullscreen' },
  argTypes: { buttonStyle: { control: 'inline-radio', options: ['current', 'transparent'] } },
  args: { buttonStyle: 'transparent' },
  render: (args) => <Preview buttonStyle={args.buttonStyle} />,
} satisfies Meta<typeof SiriWelcomeDialog>
export default meta
type Story = StoryObj<typeof meta>
export const Default: Story = {}
export const Transparent: Story = {
  name: 'Transparent · Expert Team glass',
  args: { buttonStyle: 'transparent' },
}
