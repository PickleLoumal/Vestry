import {
  AiCloud01Icon,
  Bug01Icon,
  DashboardCircleIcon,
  File01Icon,
  GitForkIcon,
  Message01Icon,
  PackageIcon,
  Plug01Icon,
  PlusSignIcon,
  Target02Icon,
  ZapIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { Meta, StoryObj } from '@storybook/react-vite'

import { CodexCommandMenu, CodexCommandMenuItem, CodexCommandMenuList } from './CodexCommandMenu'

const meta = {
  title: 'Codex/Command menu',
  component: CodexCommandMenu,
  parameters: { layout: 'padded' },
} satisfies Meta<typeof CodexCommandMenu>

export default meta
type Story = StoryObj<typeof meta>

const commands = [
  [AiCloud01Icon, 'Cloud for 006_Vestry', 'Run this chat in the cloud'],
  [Bug01Icon, 'Code review', 'Review uncommitted changes or compare against a branch'],
  [DashboardCircleIcon, 'Compact', "Compact this chat's context (52% full)"],
  [
    GitForkIcon,
    'Continue in new chat',
    'Create a new chat in the current workspace or a new worktree',
  ],
  [ZapIcon, 'Fast', '1.5x speed, increased usage'],
  [Message01Icon, 'Feedback', 'Send feedback about this chat'],
  [Target02Icon, 'Goal', 'Set a goal to keep pursuing'],
  [File01Icon, 'Init', 'Create an AGENTS.md file with instructions for Codex'],
  [Plug01Icon, 'MCP', 'Show MCP server status'],
  [PackageIcon, 'Model', 'GPT-5.6 Sol'],
] as const

export const Default: Story = {
  render: () => (
    <div className="w-[min(100%,760px)] bg-white p-4">
      <CodexCommandMenu aria-label="Codex commands">
        <CodexCommandMenuList>
          {commands.map(([icon, title, description], index) => (
            <CodexCommandMenuItem
              key={title}
              icon={<HugeiconsIcon icon={icon} />}
              title={title}
              description={description}
              selected={index === 0}
            />
          ))}
          <CodexCommandMenuItem
            icon={<HugeiconsIcon icon={PlusSignIcon} />}
            title="New chat"
            description="Start a blank chat in the same workspace"
            disabled
          />
        </CodexCommandMenuList>
      </CodexCommandMenu>
    </div>
  ),
}
