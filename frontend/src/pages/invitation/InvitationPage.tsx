import { ArrowLeft, ArrowRight } from 'lucide-react'
import { Fragment, useRef, useState } from 'react'
import { VellumPage } from './VellumPage'
import emilyNameImageUrl from './assets/chenyanxi-emily-fine-script-v1.png'
import mikeNameImageUrl from './assets/huangjiangjiang-mike-fine-script-v1.png'
import lydiaNameImageUrl from './assets/liukexin-lydia-fine-script-v1.png'
import '../../components/ui/button-surface.css'
import francisNameImageUrl from './assets/guoyixuan-francis-fine-script-v1.png'
import quoteLeftImageUrl from './assets/highlighter-quote-left-v1.png'
import quoteRightImageUrl from './assets/highlighter-quote-right-v1.png'
import underlineImageUrl from './assets/highlighter-underline-v1.png'
import senderSignatureImageUrl from './assets/jiang-signature-mist-blue-v1.png'
import guestNameImageUrl from './assets/xiaohaiyang-kiona-fine-script-v1.png'
import yihengNameImageUrl from './assets/wang-yiheng-fine-script-v1.png'
import cedarNameImageUrl from './assets/yinboyan-cedar-fine-script-v1.png'
import amberNameImageUrl from './assets/baiyixuan-amber-fine-script-v1.png'

const recipients = [
  { name: 'Xiaohaiyang Kiona', image: guestNameImageUrl, width: 2092, height: 752 },
  { name: 'Guoyixuan Francis', image: francisNameImageUrl, width: 1916, height: 821 },
  { name: 'Chenyanxi Emily', image: emilyNameImageUrl, width: 1916, height: 821 },
  { name: 'Huangjiangjiang Mike', image: mikeNameImageUrl, width: 1916, height: 821 },
  { name: 'Liukexin Lydia', image: lydiaNameImageUrl, width: 1916, height: 821 },
  { name: 'Wang Yiheng', image: yihengNameImageUrl, width: 2092, height: 752 },
  { name: 'Yinboyan Cedar', image: cedarNameImageUrl, width: 2092, height: 752 },
  { name: 'Baiyixuan Amber', image: amberNameImageUrl, width: 2091, height: 752 },
]

// Personal invitation to the private beta.
const letterDraft = {
  paragraphs: [
    'I would like to invite you to take part in the private beta of Vestry. I think this is about the most interesting thing I have worked on in the last few months.',
    'Thank you for your interest and trust. I hope you will find Vestry useful, and that it will become a welcome part of your everyday life.',
    'I would be glad to hear your impressions as you spend time with Vestry.',
  ],
  sender: 'JIANG JIAJUN',
}

export function InvitationPage() {
  const [recipientIndex, setRecipientIndex] = useState(0)
  const recipient = recipients[recipientIndex]
  const [isCovered, setIsCovered] = useState(false)
  const [vellumReady, setVellumReady] = useState(false)
  const [vellumSettled, setVellumSettled] = useState(false)
  const letterRef = useRef<HTMLElement>(null)
  return (
    <main className="invitation-stage">
      <svg className="invitation-filter-defs" aria-hidden="true" width="0" height="0">
        <defs>
          <filter id="invitation-signature-weight" colorInterpolationFilters="sRGB">
            <feMorphology in="SourceGraphic" operator="dilate" radius="0.3" />
          </filter>
          {/* Derive paper lighting from the very same glyph alpha as the visible ink. */}
          {[
            { id: 'invitation-press-title', depth: -0.7 },
            { id: 'invitation-press-caption', depth: -0.35 },
          ].map(({ id, depth }) => (
            <filter
              key={id}
              id={id}
              x="-3%"
              y="-15%"
              width="106%"
              height="130%"
              colorInterpolationFilters="sRGB"
            >
              <feGaussianBlur in="SourceAlpha" stdDeviation="0.3" result="height" />
              <feDiffuseLighting
                in="height"
                surfaceScale={depth}
                diffuseConstant="1"
                lightingColor="white"
                result="light"
              >
                <feDistantLight azimuth="225" elevation="55" />
              </feDiffuseLighting>
              <feMorphology in="SourceAlpha" operator="dilate" radius="0.6" result="footprint" />
              <feComposite in="footprint" in2="SourceAlpha" operator="out" result="edge" />
              <feColorMatrix
                in="light"
                type="matrix"
                values="0 0 0 0 0.25  0 0 0 0 0.23  0 0 0 0 0.19  -0.45 0 0 0 0.36862"
                result="shade"
              />
              <feComposite in="shade" in2="edge" operator="in" result="recess" />
              <feColorMatrix
                in="light"
                type="matrix"
                values="0 0 0 0 1  0 0 0 0 0.99  0 0 0 0 0.97  0.6 0 0 0 -0.49149"
                result="highlight"
              />
              <feComposite in="highlight" in2="edge" operator="in" result="lip" />
              <feMerge>
                <feMergeNode in="recess" />
                <feMergeNode in="lip" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          ))}
        </defs>
      </svg>
      <div className="invitation-folio" data-covered={isCovered}>
        <article ref={letterRef} className="invitation-paper" aria-label="Vestry 邀请信版式试稿">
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
              <img
                src={recipient.image}
                alt={recipient.name}
                width={recipient.width}
                height={recipient.height}
              />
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
                          <img
                            className="invitation-ink-quote invitation-ink-quote-left"
                            src={quoteLeftImageUrl}
                            alt=""
                          />
                          Vestry
                          <img
                            className="invitation-ink-quote invitation-ink-quote-right"
                            src={quoteRightImageUrl}
                            alt=""
                          />
                          <img
                            className="invitation-ink-underline"
                            src={underlineImageUrl}
                            alt=""
                          />
                        </span>
                        {paragraph.slice(paragraph.indexOf('Vestry') + 'Vestry'.length)}
                      </>
                    ) : (
                      paragraph
                    )}
                  </p>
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
        <VellumPage
          contentKey={recipient.name}
          letterRef={letterRef}
          covered={isCovered}
          onReady={setVellumReady}
          onSettled={setVellumSettled}
        />
        <button
          type="button"
          className="invitation-page-turn"
          aria-label={isCovered ? '翻回信件' : '下一页：覆上半透明纸'}
          aria-pressed={isCovered}
          disabled={!vellumReady}
          onClick={() => setIsCovered((covered) => !covered)}
        >
          {isCovered ? <ArrowLeft size={16} aria-hidden="true" /> : null}
          <span>{isCovered ? '翻回信件' : '下一页'}</span>
          {isCovered ? null : <ArrowRight size={16} aria-hidden="true" />}
        </button>
        <div
          className="invitation-download"
          data-visible={isCovered && vellumSettled}
          inert={!isCovered || !vellumSettled}
        >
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
      </div>
      <aside className="invitation-debug" aria-label="调试：切换收件人">
        <span>调试 · 收件人</span>
        {recipients.map((person, index) => (
          <button
            key={person.name}
            type="button"
            aria-pressed={index === recipientIndex}
            onClick={() => setRecipientIndex(index)}
          >
            {person.name}
          </button>
        ))}
      </aside>
    </main>
  )
}
