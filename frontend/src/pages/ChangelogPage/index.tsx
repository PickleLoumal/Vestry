import { releaseAnchor } from '@/lib/changelogFeed'
import { useCallback, useEffect, useState } from 'react'
import { CHANGELOG_DATA, type ChangeGroup, type ChangeType } from './data'

const TAG_COLORS = new Map<string, string>([
  ['Quant', '#8b5cf6'],
  ['MCP', '#ec4899'],
  ['Frontend', '#3b82f6'],
  ['Architecture', '#f59e0b'],
  ['Strategist', '#10b981'],
  ['Core', '#64748b'],
  ['Orchestrator', '#6366f1'],
  ['RAG', '#14b8a6'],
  ['Chat UI', '#f97316'],
  ['Memory', '#a855f7'],
  ['Streaming', '#06b6d4'],
  ['Scout', '#84cc16'],
  ['Observability', '#78716c'],
  ['SDUI', '#d946ef'],
  ['Widgets', '#e879f9'],
  ['Intent', '#2dd4bf'],
  ['LangGraph', '#4ade80'],
  ['LLM', '#fbbf24'],
  ['Prompts', '#a78bfa'],
  ['SQL', '#38bdf8'],
  ['Foundation', '#9ca3af'],
  ['Savings', '#22c55e'],
  ['Firefly', '#fb923c'],
  ['Transactions', '#60a5fa'],
  ['API', '#c084fc'],
  ['Wealth Sidebar', '#facc15'],
])

// ============================================
// Tag Component with colored dot
// ============================================
function FeatureTag({ tag }: { tag: string }) {
  const color = TAG_COLORS.get(tag) ?? '#94a3b8'
  return (
    <span className="feature-tag">
      <span className="feature-tag-dot" style={{ backgroundColor: color }} />
      {tag}
    </span>
  )
}

// ============================================
// Accordion Component
// ============================================
interface AccordionProps {
  group: ChangeGroup
  defaultExpanded?: boolean
}

function Accordion({ group, defaultExpanded = false }: AccordionProps) {
  const [isExpanded, setIsExpanded] = useState(defaultExpanded)

  const toggle = useCallback(() => {
    setIsExpanded((prev) => !prev)
  }, [])

  if (group.items.length === 0) return null

  return (
    <div className="accordion">
      <button
        className="accordion-header"
        onClick={toggle}
        aria-expanded={isExpanded}
        type="button"
      >
        <span className="accordion-title">
          {group.type}
          <span className="accordion-count">({group.items.length})</span>
        </span>
        <span className={`accordion-icon ${isExpanded ? 'expanded' : ''}`}>
          <svg
            width="16"
            height="16"
            viewBox="0 0 16 16"
            fill="none"
            aria-hidden="true"
            focusable="false"
          >
            <path
              d="M4 6L8 10L12 6"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </span>
      </button>

      <div
        className={`accordion-content ${isExpanded ? 'expanded' : 'collapsed'}`}
        aria-hidden={!isExpanded}
      >
        <ul className="change-list">
          {group.items.map((item) => (
            <li key={item.title} className="change-item">
              <h4 className="change-title">{item.title}</h4>
              <p className="change-description">{item.description}</p>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

// ============================================
// Release Component
// ============================================
interface ReleaseProps {
  entry: (typeof CHANGELOG_DATA)[0]
}

function Release({ entry }: ReleaseProps) {
  const sortOrder: ChangeType[] = ['Highlights', 'Added', 'Changed', 'Fixed', 'Security']
  const sortedGroups = [...entry.groups].sort(
    (a, b) => sortOrder.indexOf(a.type) - sortOrder.indexOf(b.type)
  )

  return (
    <article className="release" id={releaseAnchor(entry.version)}>
      {/* Sticky Sidebar */}
      <aside className="release-header">
        <time className="release-date">{entry.date}</time>
        <span className="release-version">v{entry.version}</span>
        {entry.tags.length > 0 && (
          <div className="release-tags">
            {entry.tags.map((tag) => (
              <FeatureTag key={tag} tag={tag} />
            ))}
          </div>
        )}
      </aside>

      {/* Content */}
      <div className="release-content">
        <div className="release-title-row">
          <h2 className="release-title">{entry.title}</h2>
          {entry.link && (
            <a
              href={entry.link.url}
              target="_blank"
              rel="noopener noreferrer"
              className="release-link"
            >
              {entry.link.text} <span className="release-link-arrow">→</span>
            </a>
          )}
        </div>

        <p className="release-description">{entry.description}</p>

        {/* Accordion Groups */}
        <div className="changes-container">
          {sortedGroups.map((group, idx) => (
            <Accordion
              key={group.type}
              group={group}
              defaultExpanded={group.type === 'Highlights' || idx === 0}
            />
          ))}
        </div>
      </div>
    </article>
  )
}

// ============================================
// Main Component
// ============================================
export const ChangelogPage = () => {
  useEffect(() => {
    // The document hash is resolved before this client-rendered page mounts.
    const scrollToRelease = () => {
      document.getElementById(window.location.hash.slice(1))?.scrollIntoView({ block: 'start' })
    }
    scrollToRelease()
    window.addEventListener('hashchange', scrollToRelease)
    return () => window.removeEventListener('hashchange', scrollToRelease)
  }, [])
  return (
    <div className="changelog-wrapper">
      <main className="changelog">
        <header className="changelog-header">
          <h1 className="changelog-title">Changelog.</h1>
        </header>

        <div className="releases">
          {[...CHANGELOG_DATA].reverse().map((entry) => (
            <Release key={entry.version} entry={entry} />
          ))}
        </div>

        <footer className="changelog-footer">
          <div className="changelog-footer-spacer" />
          <div className="changelog-footer-content">
            <p>© 2026 Vestry</p>
          </div>
        </footer>

        <style>{`
        /* ============================================
           Full Page White Background
           ============================================ */
        .changelog-wrapper {
          position: fixed;
          top: 0;
          left: 0;
          right: 0;
          bottom: 0;
          background: var(--background);
          overflow-y: auto;
          z-index: 0;
        }

        /* ============================================
           Base Layout
           ============================================ */
        .changelog {
          max-width: 1200px;
          margin: 0 auto;
          padding: 24px;
          padding-top: 100px;
          min-height: 100vh;
          font-family: var(--font-family-sans);
          font-size: var(--vestry-type-normal-size);
          font-weight: var(--vestry-type-normal-weight);
          line-height: var(--vestry-type-normal-line-height);
          letter-spacing: 0;
          color: var(--foreground);
        }

        /* ============================================
           Header
           ============================================ */
        .changelog-header {
          margin-top: 64px;
          margin-bottom: 80px;
        }

        .changelog-title {
          font-size: var(--vestry-type-display-size);
          font-weight: var(--vestry-type-display-weight);
          line-height: var(--vestry-type-display-line-height);
          letter-spacing: var(--vestry-type-display-tracking);
          color: var(--foreground);
        }

        /* ============================================
           Release Section - Two Column Grid
           ============================================ */
        .release {
          display: grid;
          grid-template-columns: 240px 1fr;
          gap: 96px;
          padding-bottom: 64px;
          margin-bottom: 64px;
        }

        .release:last-child {
          margin-bottom: 0;
        }

        /* ============================================
           Sticky Sidebar
           ============================================ */
        .release-header {
          position: sticky;
          top: 132px;
          align-self: start;
          text-align: right;
          padding-right: 24px;
          display: flex;
          flex-direction: column;
          align-items: flex-end;
          gap: 8px;
        }

        .release-date {
          font-size: var(--vestry-type-small-size);
          font-weight: var(--vestry-type-small-weight);
          line-height: var(--vestry-type-small-line-height);
          letter-spacing: 0;
          color: var(--subtle);
        }

        .release-version {
          font-family: var(--font-family-mono);
          font-size: var(--vestry-type-small-size);
          font-weight: var(--vestry-type-small-weight);
          line-height: var(--vestry-type-small-line-height);
          letter-spacing: 0;
          color: var(--foreground);
        }

        .release-tags {
          display: flex;
          flex-direction: column;
          align-items: flex-end;
          gap: 6px;
          margin-top: 8px;
        }

        .feature-tag {
          display: flex;
          align-items: center;
          gap: 6px;
          font-size: var(--vestry-type-xs-size);
          font-weight: var(--vestry-type-xs-weight);
          line-height: var(--vestry-type-xs-line-height);
          letter-spacing: 0;
          color: var(--muted-foreground);
        }

        .feature-tag-dot {
          width: 6px;
          height: 6px;
          border-radius: 50%;
          flex-shrink: 0;
        }

        /* ============================================
           Release Content
           ============================================ */
        .release-content {
          max-width: 800px;
        }

        .release-title-row {
          display: flex;
          align-items: baseline;
          gap: 16px;
          flex-wrap: wrap;
          margin-bottom: 16px;
        }

        .release-title {
          font-size: var(--vestry-type-display-size);
          font-weight: var(--vestry-type-display-weight);
          line-height: var(--vestry-type-display-line-height);
          letter-spacing: var(--vestry-type-display-tracking);
          color: var(--foreground);
          margin: 0;
        }

        .release-link {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          font-size: var(--vestry-type-small-size);
          font-weight: var(--vestry-type-small-weight);
          line-height: var(--vestry-type-small-line-height);
          letter-spacing: 0;
          color: var(--foreground);
          text-decoration: none;
          padding: 6px 14px;
          border: 1px solid var(--border);
          border-radius: 100px;
          transition: background-color 0.2s, border-color 0.2s, transform 0.2s;
        }

        .release-link:hover {
          background-color: var(--muted);
          border-color: var(--border-strong);
          transform: translateY(-1px);
        }

        .release-link-arrow {
          font-family: var(--font-family-mono);
          transition: transform 0.2s;
        }

        .release-link:hover .release-link-arrow {
          transform: translateX(2px);
        }

        .release-description {
          font-size: var(--vestry-type-normal-size);
          font-weight: var(--vestry-type-normal-weight);
          line-height: var(--vestry-type-normal-line-height);
          letter-spacing: 0;
          color: var(--muted-foreground);
          margin-bottom: 32px;
          max-width: 640px;
        }

        /* ============================================
           Accordion
           ============================================ */
        .changes-container {
          border-top: 1px solid var(--border);
        }

        .accordion {
          border-bottom: 1px solid var(--border);
        }

        .accordion-header {
          width: 100%;
          display: flex;
          justify-content: space-between;
          align-items: center;
          padding: 24px 0;
          background: transparent;
          border: none;
          cursor: pointer;
          text-align: left;
          transition: opacity 0.2s;
        }

        .accordion-header:hover {
          opacity: 0.7;
        }

        .accordion-title {
          font-size: var(--vestry-type-normal-size);
          font-weight: var(--vestry-type-normal-weight);
          line-height: var(--vestry-type-normal-line-height);
          letter-spacing: var(--vestry-type-title-tracking);
          color: var(--foreground);
        }

        .accordion-count {
          color: var(--subtle);
          font-size: var(--vestry-type-small-size);
          font-weight: var(--vestry-type-small-weight);
          line-height: var(--vestry-type-small-line-height);
          letter-spacing: 0;
          margin-left: 6px;
        }

        .accordion-icon {
          display: flex;
          align-items: center;
          color: var(--subtle);
          transition: transform 0.3s;
        }

        .accordion-icon.expanded {
          transform: rotate(180deg);
        }

        .accordion-content {
          overflow: hidden;
          transition: max-height 0.4s ease, opacity 0.4s ease;
        }

        .accordion-content.collapsed {
          max-height: 0;
          opacity: 0;
        }

        .accordion-content.expanded {
          max-height: 5000px;
          opacity: 1;
          padding-bottom: 32px;
        }

        /* ============================================
           Change List Items
           ============================================ */
        .change-list {
          list-style: none;
          padding: 0;
          margin: 0;
          display: flex;
          flex-direction: column;
          gap: 32px;
          padding-top: 16px;
        }

        .change-item {
          display: flex;
          flex-direction: column;
          gap: 8px;
        }

        .change-title {
          font-size: var(--vestry-type-normal-size);
          font-weight: var(--vestry-type-normal-weight);
          line-height: var(--vestry-type-normal-line-height);
          letter-spacing: var(--vestry-type-title-tracking);
          color: var(--foreground);
          margin: 0;
        }

        .change-description {
          font-size: var(--vestry-type-normal-size);
          font-weight: var(--vestry-type-normal-weight);
          line-height: var(--vestry-type-normal-line-height);
          letter-spacing: 0;
          color: var(--muted-foreground);
          margin: 0;
        }

        /* ============================================
           Footer
           ============================================ */
        .changelog-footer {
          display: grid;
          grid-template-columns: 240px 1fr;
          gap: 96px;
          margin-top: 128px;
          padding-top: 48px;
          border-top: 1px solid var(--border);
          color: var(--subtle);
          font-size: var(--vestry-type-small-size);
          font-weight: var(--vestry-type-small-weight);
          line-height: var(--vestry-type-small-line-height);
          letter-spacing: 0;
        }

        .changelog-footer-content {
          max-width: 800px;
        }

        /* ============================================
           Responsive
           ============================================ */
        @media (max-width: 900px) {
          .changelog {
            padding: 16px;
            padding-top: 80px;
          }

          .changelog-header {
            margin-top: 32px;
            margin-bottom: 48px;
          }

          .release {
            grid-template-columns: 1fr;
            gap: 16px;
            margin-bottom: 64px;
          }

          .release-header {
            position: static;
            text-align: left;
            padding-right: 0;
            flex-direction: row;
            flex-wrap: wrap;
            align-items: baseline;
            gap: 12px;
            padding-bottom: 16px;
            border-bottom: 1px solid var(--border);
          }

          .release-tags {
            flex-direction: row;
            flex-wrap: wrap;
            align-items: center;
            margin-top: 0;
          }

          .changelog-footer {
            grid-template-columns: 1fr;
            gap: 32px;
            margin-top: 64px;
          }

          .changelog-footer-spacer {
            display: none;
          }
        }
      `}</style>
      </main>
    </div>
  )
}
