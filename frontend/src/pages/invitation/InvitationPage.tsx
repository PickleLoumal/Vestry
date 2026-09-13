import { ArrowRight } from 'lucide-react'
import { Fragment } from 'react'
import '../../components/ui/button-surface.css'
import senderSignatureImageUrl from './assets/jiang-signature-mist-blue-v1.png'
import guestNameImageUrl from './assets/xiaohaiyang-kiona-fine-script-v1.png'

// Personal invitation to the private beta.
const letterDraft = {
  recipient: 'Xiaohaiyang Kiona',
  paragraphs: [
    'I would like to invite you to take part in the private beta of Vestry. I think this is about the most interesting thing I have worked on in the last few months.',
    'Thank you for your interest and trust. I hope you will find Vestry useful, and that it will become a welcome part of your everyday life.',
    'I would be glad to hear your impressions as you spend time with Vestry.',
  ],
  sender: 'JIANG JIAJUN',
}

export function InvitationPage() {
  return (
    <main className="invitation-stage">
      <svg className="invitation-filter-defs" aria-hidden="true" width="0" height="0">
        <defs>
          <filter id="invitation-signature-weight" colorInterpolationFilters="sRGB">
            <feMorphology in="SourceGraphic" operator="dilate" radius="0.3" />
          </filter>
          <filter
            id="invitation-letterpress"
            x="-10%"
            y="-40%"
            width="120%"
            height="180%"
            colorInterpolationFilters="sRGB"
          >
            {/* Slight ink variation lets the paper show through without blurring the type. */}
            <feTurbulence
              type="fractalNoise"
              baseFrequency="0.7"
              numOctaves="2"
              seed="17"
              result="fibres"
            />
            <feColorMatrix
              in="fibres"
              type="matrix"
              values="0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0.08 0 0 0 0.92"
              result="inkCoverage"
            />
            <feComposite in="SourceGraphic" in2="inkCoverage" operator="in" result="printedInk" />
            {/* Diffuse relief lighting is separate from the crisp ink silhouette. */}
            <feGaussianBlur in="SourceAlpha" stdDeviation="0.65" result="softEdge" />
            <feOffset in="softEdge" dx="-0.2" dy="-0.4" result="upperEdge" />
            <feComposite in="upperEdge" in2="SourceAlpha" operator="out" result="recessRim" />
            <feFlood floodColor="#514b43" floodOpacity="0.24" result="rimColor" />
            <feComposite in="rimColor" in2="recessRim" operator="in" result="rimShadow" />
            <feOffset in="softEdge" dx="0.25" dy="0.7" result="lowerEdge" />
            <feComposite in="SourceAlpha" in2="lowerEdge" operator="out" result="innerEdge" />
            <feFlood floodColor="#302b25" floodOpacity="0.65" result="shadowColor" />
            <feComposite in="shadowColor" in2="innerEdge" operator="in" result="innerShadow" />
            <feComposite in="lowerEdge" in2="SourceAlpha" operator="out" result="paperLip" />
            <feFlood floodColor="#fffdf5" floodOpacity="0.8" result="lightColor" />
            <feComposite in="lightColor" in2="paperLip" operator="in" result="paperLight" />
            <feMerge>
              <feMergeNode in="rimShadow" />
              <feMergeNode in="paperLight" />
              <feMergeNode in="printedInk" />
              <feMergeNode in="innerShadow" />
            </feMerge>
          </filter>
        </defs>
      </svg>
      <article className="invitation-paper" aria-label="Vestry 邀请信版式试稿">
        <header className="invitation-letterhead">
          <span className="invitation-letterhead-name" lang="en">
            <span className="invitation-name-leviathan">Leviathan</span>
            <span className="invitation-name-vestry">vestry</span>
            <sup>1</sup>
          </span>
          <time className="invitation-date" dateTime="2026-09-13" lang="en">
            September 13, 2026
          </time>
          <span className="invitation-letterhead-description" lang="en">
            Has the pleasure of inviting
          </span>
          <h1 className="invitation-guest-name" lang="en">
            <img src={guestNameImageUrl} alt={letterDraft.recipient} width={2092} height={752} />
          </h1>
        </header>

        <div className="invitation-content" lang="en">
          <div className="invitation-body">
            {letterDraft.paragraphs.map((paragraph, index) => (
              <Fragment key={paragraph}>
                <p>
                  {index === 0 ? (
                    <>
                      {paragraph.slice(0, paragraph.indexOf('Vestry'))}
                      <span className="invitation-marked-word">
                        <svg
                          className="invitation-ink-quote invitation-ink-quote-left"
                          viewBox="0 0 20 24"
                          aria-hidden="true"
                        >
                          <path d="M3 3 Q0 12 3 19 L7 20 Q5 11 8 4 Z M13 1 Q10 9 13 17 L17 18 Q15 9 18 2 Z" />
                        </svg>
                        Vestry
                        <svg
                          className="invitation-ink-quote invitation-ink-quote-right"
                          viewBox="0 0 20 24"
                          aria-hidden="true"
                        >
                          <path d="M3 3 Q0 12 3 19 L7 20 Q5 11 8 4 Z M13 1 Q10 9 13 17 L17 18 Q15 9 18 2 Z" />
                        </svg>
                        <svg
                          className="invitation-ink-underline"
                          viewBox="0 0 100 12"
                          preserveAspectRatio="none"
                          aria-hidden="true"
                        >
                          <path d="M1 3 Q5 6 13 5 L32 4 Q48 5 64 2 Q81 0 98 3 L99 9 Q83 6 66 8 Q48 11 31 9 L12 11 Q3 11 1 7 Z" />
                        </svg>
                      </span>
                      {paragraph.slice(paragraph.indexOf('Vestry') + 'Vestry'.length)}
                    </>
                  ) : (
                    paragraph
                  )}
                </p>
                {index === 1 && (
                  <div className="invitation-download">
                    <a
                      className="vestry-action-button invitation-download-button"
                      data-action-tone="dark"
                      href="https://github.com/PickleLoumal/Vestry-Releases/releases"
                      target="_blank"
                      rel="noreferrer"
                    >
                      Download Vestry
                      <ArrowRight size={16} strokeWidth={1.75} aria-hidden="true" />
                    </a>
                  </div>
                )}
              </Fragment>
            ))}
          </div>

          <footer className="invitation-signoff">
            <p className="invitation-closing">Very sincerely yours,</p>
            <div className="invitation-signature-block">
              <img
                className="invitation-sender-signature"
                src={senderSignatureImageUrl}
                alt=""
                width={2023}
                height={777}
              />
              <p className="invitation-sender" lang="en">
                {letterDraft.sender}
              </p>
              <p className="invitation-sender-role">Founder, CEO</p>
            </div>
          </footer>
        </div>
      </article>
    </main>
  )
}
