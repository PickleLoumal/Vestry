import type { CSSProperties } from 'react'
import { ResponseThumbIcon } from './ResponseThumbIcon'
import './bad-response-feedback.css'

// Short, gently wavering, tapered strokes: manga's lighthearted "gloom" mark.
const GLOOM_LINES = [
  {
    path: 'M1.5 3 Q2.1 2.4 2.6 3 Q2.9 5 2.4 6.8 Q2.1 8 2.5 10.2 Q1.4 8.5 1.6 6.6 Q1.9 4.8 1.5 3Z',
    delay: 120,
  },
  {
    path: 'M4.5 1.6 Q5.1 1 5.7 1.7 Q6.1 4 5.5 6.8 Q5.1 9 5.7 13 Q4.5 10.7 4.5 8.2 Q4.9 4.7 4.5 1.6Z',
    delay: 50,
  },
  {
    path: 'M8.1 .8 Q8.7 .2 9.4 .9 Q9.8 3.7 9.1 6.8 Q8.7 10 9.3 14.6 Q7.9 12 8 9.4 Q8.6 5.2 8.1 .8Z',
    delay: 0,
  },
  {
    path: 'M11.7 2 Q12.3 1.4 12.9 2.1 Q13.2 4.4 12.6 6.7 Q12.3 8.8 12.8 11.7 Q11.6 9.6 11.7 7.7 Q12.1 4.7 11.7 2Z',
    delay: 80,
  },
  {
    path: 'M15.1 3.8 Q15.6 3.2 16.2 3.9 Q16.5 5.6 16 7 Q15.7 8.3 16.1 9.8 Q15 8.8 15.1 7.3 Q15.5 5.2 15.1 3.8Z',
    delay: 160,
  },
]

export function BadResponseIcon({
  active,
  gloom,
  onGloomComplete,
}: {
  active: boolean
  gloom: number
  onGloomComplete: () => void
}) {
  return (
    <span className="relative inline-flex" aria-hidden>
      {gloom > 0 && (
        <span
          key={`gloom-${gloom}`}
          className="vestry-feedback-gloom"
          onAnimationEnd={(event) => {
            if (event.target === event.currentTarget) onGloomComplete()
          }}
        >
          <span className="vestry-feedback-gloom-shade" />
          <svg
            className="vestry-feedback-gloom-ink"
            viewBox="0 0 18 18"
            aria-hidden="true"
            focusable="false"
          >
            {GLOOM_LINES.map((line) => (
              <path
                key={line.path}
                d={line.path}
                className="vestry-feedback-gloom-line"
                style={{ '--gloom-delay': `${line.delay}ms` } as CSSProperties}
              />
            ))}
          </svg>
        </span>
      )}
      <span
        key={gloom}
        className={`relative z-[1] inline-flex${gloom ? ' vestry-feedback-thumb-sink' : ''}`}
      >
        <ResponseThumbIcon direction="down" active={active} />
      </span>
    </span>
  )
}
