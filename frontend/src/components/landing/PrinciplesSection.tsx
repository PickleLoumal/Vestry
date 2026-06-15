import { StaggerReveal } from './motion'
import { SectionTitle } from './primitives'

type PrincipleVisual = 'motion' | 'decisions' | 'computed'

const principles = [
  {
    visual: 'motion' as const,
    title: 'Built for financial motion.',
    body: 'Your money does not sit still. Vestry tracks the changing shape of your cash flow, recurring bills, card cycles, goals, and commitments — so advice stays tied to the life you are actually living.',
  },
  {
    visual: 'decisions' as const,
    title: 'Built for decisions.',
    body: 'Ask before you spend, save, adjust a goal, or commit. Vestry turns the moving parts into scenarios, tradeoffs, and concrete next steps — so each answer helps you decide what to do now.',
  },
  {
    visual: 'computed' as const,
    title: 'Computed, not guessed.',
    body: 'Every balance, cash-flow read, and scenario comes from structured records or a quantitative engine — never from the language model. The AI supplies judgment, not invented numbers.',
  },
]

const MOTION_ORBIT_PATH =
  'M 110.0 56.0 L 113.5 58.6 L 117.0 61.2 L 120.5 63.7 L 124.0 66.0 L 127.4 68.2 L 130.7 70.1 L 133.9 71.9 L 137.0 73.3 L 140.0 74.5 L 142.9 75.3 L 145.6 75.8 L 148.2 76.0 L 150.6 75.8 L 152.8 75.3 L 154.9 74.5 L 156.8 73.3 L 158.4 71.9 L 159.9 70.1 L 161.1 68.2 L 162.2 66.0 L 163.0 63.7 L 163.5 61.2 L 163.9 58.6 L 164.0 56.0 L 163.9 53.4 L 163.5 50.8 L 163.0 48.3 L 162.2 46.0 L 161.1 43.8 L 159.9 41.9 L 158.4 40.1 L 156.8 38.7 L 154.9 37.5 L 152.8 36.7 L 150.6 36.2 L 148.2 36.0 L 145.6 36.2 L 142.9 36.7 L 140.0 37.5 L 137.0 38.7 L 133.9 40.1 L 130.7 41.9 L 127.4 43.8 L 124.0 46.0 L 120.5 48.3 L 117.0 50.8 L 113.5 53.4 L 110.0 56.0 L 106.5 58.6 L 103.0 61.2 L 99.5 63.7 L 96.0 66.0 L 92.6 68.2 L 89.3 70.1 L 86.1 71.9 L 83.0 73.3 L 80.0 74.5 L 77.1 75.3 L 74.4 75.8 L 71.8 76.0 L 69.4 75.8 L 67.2 75.3 L 65.1 74.5 L 63.2 73.3 L 61.6 71.9 L 60.1 70.1 L 58.9 68.2 L 57.8 66.0 L 57.0 63.7 L 56.5 61.2 L 56.1 58.6 L 56.0 56.0 L 56.1 53.4 L 56.5 50.8 L 57.0 48.3 L 57.8 46.0 L 58.9 43.8 L 60.1 41.9 L 61.6 40.1 L 63.2 38.7 L 65.1 37.5 L 67.2 36.7 L 69.4 36.2 L 71.8 36.0 L 74.4 36.2 L 77.1 36.7 L 80.0 37.5 L 83.0 38.7 L 86.1 40.1 L 89.3 41.9 L 92.6 43.8 L 96.0 46.0 L 99.5 48.3 L 103.0 50.8 L 106.5 53.4 L 110.0 56.0 Z'

function PrincipleGlyph({ visual }: { visual: PrincipleVisual }) {
  const stroke = 'stroke-zinc-800'
  const softStroke = 'stroke-zinc-300'
  const panel = 'fill-zinc-50'

  return (
    <div className="mb-7 flex h-[112px] w-full items-center">
      <svg
        viewBox="0 0 220 112"
        className="h-[92px] w-[176px] overflow-visible text-zinc-900"
        role="img"
        aria-hidden="true"
      >
        {visual === 'motion' ? (
          <>
            <path
              d={MOTION_ORBIT_PATH}
              className={stroke}
              fill="none"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            <circle cx="110" cy="56" r="8" fill="#fff" stroke="#27272a" strokeWidth="1.8" />
          </>
        ) : null}

        {visual === 'decisions' ? (
          <>
            <path d="M110 17 151 56 110 95 69 56Z" className={panel} />
            <path
              d="M110 17 151 56 110 95 69 56Z"
              className={stroke}
              fill="none"
              strokeWidth="1.8"
              strokeLinejoin="round"
            />
            <path
              d="M110 17v78M69 56h82M84 32l52 48M136 32 84 80"
              className={softStroke}
              fill="none"
              strokeWidth="1.5"
              strokeLinecap="round"
            />
            <circle cx="110" cy="56" r="7" fill="#fff" stroke="#27272a" strokeWidth="1.8" />
          </>
        ) : null}

        {visual === 'computed' ? (
          <>
            <path
              d="M64 36h92M56 56h108M64 76h92"
              className={softStroke}
              fill="none"
              strokeWidth="1.6"
              strokeLinecap="round"
            />
            <path
              d="M70 80 150 32"
              className={stroke}
              fill="none"
              strokeWidth="1.9"
              strokeLinecap="round"
            />
            <circle cx="84" cy="72" r="9" fill="#fff" stroke="#27272a" strokeWidth="1.8" />
            <circle cx="110" cy="56" r="9" fill="#fff" stroke="#27272a" strokeWidth="1.8" />
            <circle cx="136" cy="40" r="9" fill="#fff" stroke="#27272a" strokeWidth="1.8" />
          </>
        ) : null}
      </svg>
    </div>
  )
}

export function PrinciplesSection() {
  return (
    <section className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="AI built for your money."
          sub="A financial answer is only useful if you can stake a decision on it. Vestry is designed around three rules that make that possible."
        />

        <StaggerReveal
          staggerDelay={0.08}
          className="mt-14 grid grid-cols-1 md:grid-cols-3 gap-10 md:gap-12"
        >
          {principles.map((p) => (
            <div key={p.title}>
              <PrincipleGlyph visual={p.visual} />
              <h3 className="text-[16px] font-medium tracking-tight text-zinc-900 mb-2.5">
                {p.title}
              </h3>
              <p className="text-justify text-[14px] text-zinc-600 leading-[1.65] tracking-[-0.005em] [text-align-last:left]">
                {p.body}
              </p>
            </div>
          ))}
        </StaggerReveal>
      </div>
    </section>
  )
}
