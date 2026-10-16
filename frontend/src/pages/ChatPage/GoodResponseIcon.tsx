import type { CSSProperties } from 'react'
import { ResponseThumbIcon } from './ResponseThumbIcon'
import './good-response-feedback.css'

const CONFETTI = [
  { x: -26, y: -16, rotation: -125, color: '#e9b85a' },
  { x: -20, y: -29, rotation: 90, color: '#e78d83' },
  { x: -10, y: -35, rotation: -65, color: '#8bbba4' },
  { x: 2, y: -38, rotation: 150, color: '#99a9dc' },
  { x: 14, y: -31, rotation: -110, color: '#c9a0ce' },
  { x: 25, y: -22, rotation: 135, color: '#e9b85a' },
  { x: 29, y: -9, rotation: -70, color: '#8bbba4' },
  { x: -29, y: -3, rotation: 110, color: '#99a9dc' },
]

export function GoodResponseIcon({
  active,
  burst,
  onBurstComplete,
}: {
  active: boolean
  burst: number
  onBurstComplete: () => void
}) {
  return (
    <span className="relative inline-flex" aria-hidden>
      <span key={burst} className={burst ? 'vestry-feedback-thumb-pop inline-flex' : 'inline-flex'}>
        <ResponseThumbIcon direction="up" active={active} />
      </span>
      {burst > 0 && (
        <span
          key={`burst-${burst}`}
          className="vestry-feedback-confetti"
          onAnimationEnd={(event) => {
            if (event.target === event.currentTarget) onBurstComplete()
          }}
        >
          {CONFETTI.map((piece, index) => (
            <span
              key={piece.x}
              className="vestry-feedback-confetti-piece"
              style={
                {
                  '--confetti-x': `${piece.x}px`,
                  '--confetti-y': `${piece.y}px`,
                  '--confetti-rotation': `${piece.rotation}deg`,
                  '--confetti-delay': `${280 + index * 10}ms`,
                  backgroundColor: piece.color,
                } as CSSProperties
              }
            />
          ))}
        </span>
      )}
    </span>
  )
}
