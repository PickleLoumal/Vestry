import type { Meta, StoryObj } from '@storybook/react-vite'
import { useState } from 'react'
import { Button } from './Button'
import { OrbitCarousel, type OrbitCarouselProps } from './OrbitCarousel'

const keys = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']
const referenceSurface = {
  maxWidth: 640,
  background: 'linear-gradient(180deg, #fdfdfd 0%, #fcfcfc 55%, #eaeaea 100%)',
}

const meta = {
  title: 'UI/OrbitCarousel',
  component: OrbitCarousel,
  parameters: { layout: 'centered' },
  decorators: [
    (Story) => (
      <div style={{ width: 'min(640px, calc(100vw - 32px))' }}>
        <Story />
      </div>
    ),
  ],
  args: {
    children: keys.map((key) => <span key={key} />),
    style: referenceSurface,
    decorative: true,
    pauseLabel: '暂停',
    playLabel: '播放',
    reducedMotionLabel: '已减少动态效果',
  },
  argTypes: {
    children: { control: false },
    direction: { control: 'select', options: ['clockwise', 'counterclockwise'] },
    duration: { control: { type: 'range', min: 1, max: 20, step: 0.2 } },
    blur: { control: { type: 'range', min: 0, max: 12, step: 0.5 } },
    radiusX: { control: { type: 'range', min: 0, max: 240, step: 5 } },
  },
} satisfies Meta<typeof OrbitCarousel>

export default meta
type Story = StoryObj<typeof meta>

export const Reference: Story = {}

/** Regression: portrait artwork must not grow the card's grid row. */
export const IntrinsicImageSizes: Story = {
  args: {
    decorative: false,
    children: [
      [80, 180],
      [180, 80],
      [80, 80],
    ].map(([width, height]) => (
      <span key={`${width}-${height}`} style={{ display: 'block', width: '100%', height: '100%' }}>
        <img
          alt={`${width} by ${height} artwork`}
          src={`data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="100%" height="100%" fill="#9866df"/></svg>`)}`}
          style={{ display: 'block', width: '100%', height: '100%', objectFit: 'contain' }}
        />
      </span>
    )),
  },
}

export const CustomContent: Story = {
  args: {
    decorative: false,
    label: 'Available tools',
    itemWidth: 88,
    itemHeight: 64,
    radiusX: 165,
    radiusY: 28,
    duration: 10,
    pauseOnHover: true,
    itemStyle: {
      background: 'var(--card)',
      border: '1px solid var(--border)',
      color: 'var(--foreground)',
    },
    children: ['Search', 'Reports', 'Calendar', 'Notes', 'Settings', 'Help'].map((name) => (
      <Button key={name} variant="ghost" size="sm" onClick={() => window.alert(name)}>
        {name}
      </Button>
    )),
  },
}

function ControlledExample(args: OrbitCarouselProps) {
  const [playing, setPlaying] = useState(false)
  const [visible, setVisible] = useState(true)
  const [count, setCount] = useState(8)
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" onClick={() => setPlaying((value) => !value)}>
          {playing ? '暂停全部' : '播放全部'}
        </Button>
        <Button variant="outline" onClick={() => setVisible((value) => !value)}>
          {visible ? '卸载组件' : '挂载组件'}
        </Button>
        <Button variant="outline" onClick={() => setCount((value) => (value === 8 ? 4 : 8))}>
          {count === 8 ? '切换为 4 张' : '切换为 8 张'}
        </Button>
      </div>
      {visible && (
        <>
          <OrbitCarousel {...args} playing={playing} onPlayingChange={setPlaying}>
            {keys.slice(0, count).map((key) => (
              <span key={key} />
            ))}
          </OrbitCarousel>
          <OrbitCarousel
            {...args}
            playing={playing}
            onPlayingChange={setPlaying}
            direction="clockwise"
            duration={12}
            itemStyle={{ background: '#9866df' }}
          >
            {keys.slice(0, 5).map((key) => (
              <span key={key} />
            ))}
          </OrbitCarousel>
        </>
      )}
    </div>
  )
}

export const ControlledAndMultipleInstances: Story = {
  render: (args) => <ControlledExample {...args} />,
}
export const Narrow: Story = {
  decorators: [
    (Story) => (
      <div style={{ width: 288 }}>
        <Story />
      </div>
    ),
  ],
}
export const Empty: Story = { args: { children: null } }
export const SingleCard: Story = { args: { children: <span /> } }
