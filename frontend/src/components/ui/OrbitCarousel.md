# OrbitCarousel

Reusable React component for the reference video's elliptical card motion. It owns
position, tilt, depth, blur, stacking and playback. Callers own card content and the
surrounding surface. It has no API, router, account or application-state dependency.

```tsx
import { OrbitCarousel } from '@/components/ui/OrbitCarousel'

const cards = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']

<OrbitCarousel
  decorative
  style={{ maxWidth: 640, background: '#fafafa' }}
  pauseLabel="暂停"
  playLabel="播放"
  reducedMotionLabel="已减少动态效果"
>
  {cards.map((id) => <span key={id} />)}
</OrbitCarousel>
```

Each direct child is one card, so count follows content. Pass a keyed array for
dynamic lists; a fragment is one card, not a group of cards. Empty content creates
an empty surface; one card is centered and static. Content is never cloned.

## Custom content and controlled playback

```tsx
const [playing, setPlaying] = useState(true)

<OrbitCarousel
  playing={playing}
  onPlayingChange={setPlaying}
  label="Available tools"
  duration={10}
  direction="clockwise"
  itemWidth={96}
  itemHeight={72}
  radiusX={170}
  radiusY={26}
  pauseOnHover
  itemStyle={{ background: 'var(--card)', borderRadius: 14 }}
>
  {tools.map((tool) => (
    <Button key={tool.id} variant="ghost" onClick={() => openTool(tool.id)}>
      {tool.name}
    </Button>
  ))}
</OrbitCarousel>
```

Cards accept arbitrary React content: images, SVG, icons and nested components.
Supply image `alt` text and accessible names for actions. Style the inner surface
with `itemClassName`/`itemStyle`; its transforms do not conflict with the animated
outer wrapper. Colors and radii also accept inherited `--orbit-card-background`
and `--orbit-card-radius` CSS variables. The default card is blue; the component
background is transparent. The reference story supplies the original gradient.

## Props

| Prop | Default | Contract |
| --- | --- | --- |
| `children` | Required | Direct children, one per card |
| `playing` | Uncontrolled | Parent-owned playback intent |
| `defaultPlaying` | `true` | Initial uncontrolled playback intent |
| `onPlayingChange` | — | Called only when the playback button requests a change |
| `duration` | `6.4` | Seconds per full revolution, minimum `0.1` |
| `direction` | `counterclockwise` | `clockwise` moves the front card toward the right |
| `itemWidth`, `itemHeight` | `64`, `64` | Card size in scene pixels, minimum `1` |
| `radiusX`, `radiusY` | `110`, `17` | Horizontal and vertical ellipse radii, minimum `0` |
| `tilt` | `23` | Maximum tilt in degrees, clamped to `[-180, 180]` |
| `blur` | `6` | Rear-card blur in scene pixels, minimum `0` |
| `backScale`, `backOpacity` | `0.79`, `0.1` | Rear-card scale and opacity, clamped to `[0, 1]` |
| `viewBoxWidth`, `viewBoxHeight` | `600`, `420` | Scene coordinate system and aspect ratio |
| `pauseOnHover` | `false` | Pause over the entire carousel, including its controls; resume on leave |
| `showControls` | `true` | Built-in playback button; provide an external control when hiding it |
| `controlsPlacement` | `footer` | `overlay` places the control at the center and blurs the full scene while hover-paused; pointer leave restores playback and clarity. Keyboard focus and touch also expose the control. |
| `decorative` | `false` | Set card list `aria-hidden` and `inert`; disables its interactions |
| `label` | `Rotating cards` | Accessible name of the content list |
| `pauseLabel`, `playLabel` | `Pause`, `Play` | Localizable accessible names and hover titles for the icon button |
| `reducedMotionLabel` | `Motion reduced` | Disabled control label under reduced motion |
| `className`, `style` | — | Outer container, including width/background |
| `itemClassName`, `itemStyle` | — | Inner card surfaces |

All numeric inputs are finite-normalized; non-finite inputs use their defaults.
The scene scales with its container width. Its view box expands when necessary
to contain large radii, tilted cards and blur. Adjust the view box to change
framing, and set an outer `maxWidth` when a bounded presentation is desired.

## Lifecycle and accessibility

- Frames update DOM transforms directly; card components do not rerender per frame.
- Pausing preserves phase. Changes to parameters or children do not reset rotation.
- Each instance owns and cleans up its frame, observers and media/visibility listeners.
- No frames are requested while paused, offscreen, hidden, zero-sized, empty or single-card.
- Reduced motion is checked before starting, follows live preference changes, and
  disables playback while enabled. Playback intent remains unchanged.
- Keyboard focus inside a card pauses movement and makes that card clear and
  unobstructed. Removing a focused card releases that pause.
- SSR is safe: no browser globals are accessed during render. The first client
  effect measures the scene; the server-rendered content list remains available
  to assistive technology, and the visual is revealed after measurement.

This is an orbit animation, not a paginated selection carousel. It does not add
swiping, selection or slide navigation. Keep long, essential reading content out
of moving and partially occluded cards.

## Examples and dependencies

Storybook: **UI / OrbitCarousel**. Stories include the reference, custom content,
controlled playback with independent instances, dynamic count, unmount/remount,
narrow width, empty content and a single card.

The animation needs React and the colocated CSS. The built-in playback control
uses Vestry's shared `Button` and Hugeicons pause/play icons; when copying outside
Vestry, use the destination design system's button and icons (preserving `type`,
`disabled`, `aria-label`, `aria-controls` and `onClick`). No new npm dependencies
are required.
