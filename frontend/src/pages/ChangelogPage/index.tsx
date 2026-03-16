import { useState, useCallback } from 'react';
import { CHANGELOG_DATA, type ChangeType, type ChangeGroup } from './data';

// ============================================
// Type Labels (ALFIE-style)
// ============================================
const TYPE_LABELS: Record<ChangeType, string> = {
  Highlights: 'Highlights',
  Added: 'Added',
  Changed: 'Changed',
  Fixed: 'Fixed',
  Security: 'Security',
};

const TAG_COLORS: Record<string, string> = {
  'Quant': '#8b5cf6',       // Purple
  'MCP': '#ec4899',         // Pink
  'Frontend': '#3b82f6',    // Blue
  'Architecture': '#f59e0b', // Amber
  'Strategist': '#10b981',  // Emerald
  'Core': '#64748b',        // Slate
  'Orchestrator': '#6366f1', // Indigo
  'RAG': '#14b8a6',         // Teal
  'Chat UI': '#f97316',     // Orange
  'Memory': '#a855f7',      // Purple
  'Streaming': '#06b6d4',   // Cyan
  'Scout': '#84cc16',       // Lime
  'Observability': '#78716c', // Stone
  'SDUI': '#d946ef',        // Fuchsia
  'Widgets': '#e879f9',     // Pink
  'Intent': '#2dd4bf',      // Teal
  'LangGraph': '#4ade80',   // Green
  'LLM': '#fbbf24',         // Yellow
  'Prompts': '#a78bfa',     // Violet
  'SQL': '#38bdf8',         // Sky
  'Foundation': '#9ca3af',  // Gray
  'Savings': '#22c55e',     // Green
  'Firefly': '#fb923c',     // Orange
  'Transactions': '#60a5fa', // Blue
  'API': '#c084fc',         // Purple
  'Wealth Sidebar': '#facc15', // Yellow
};

// ============================================
// Tag Component with colored dot
// ============================================
function FeatureTag({ tag }: { tag: string }) {
  const color = TAG_COLORS[tag] || '#94a3b8';
  return (
    <span className="feature-tag">
      <span className="feature-tag-dot" style={{ backgroundColor: color }} />
      {tag}
    </span>
  );
}

// ============================================
// Accordion Component
// ============================================
interface AccordionProps {
  group: ChangeGroup;
  defaultExpanded?: boolean;
}

function Accordion({ group, defaultExpanded = false }: AccordionProps) {
  const [isExpanded, setIsExpanded] = useState(defaultExpanded);

  const toggle = useCallback(() => {
    setIsExpanded((prev) => !prev);
  }, []);

  if (group.items.length === 0) return null;

  return (
    <div className="accordion">
      <button
        className="accordion-header"
        onClick={toggle}
        aria-expanded={isExpanded}
        type="button"
      >
        <span className="accordion-title">
          {TYPE_LABELS[group.type]}
          <span className="accordion-count">({group.items.length})</span>
        </span>
        <span className={`accordion-icon ${isExpanded ? 'expanded' : ''}`}>
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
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
          {group.items.map((item, idx) => (
            <li key={idx} className="change-item">
              <h4 className="change-title">{item.title}</h4>
              <p className="change-description">{item.description}</p>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

// ============================================
// Release Component
// ============================================
interface ReleaseProps {
  entry: (typeof CHANGELOG_DATA)[0];
}

function Release({ entry }: ReleaseProps) {
  const sortOrder: ChangeType[] = ['Highlights', 'Added', 'Changed', 'Fixed', 'Security'];
  const sortedGroups = [...entry.groups].sort(
    (a, b) => sortOrder.indexOf(a.type) - sortOrder.indexOf(b.type)
  );

  return (
    <article className="release">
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
              key={idx}
              group={group}
              defaultExpanded={group.type === 'Highlights' || idx === 0}
            />
          ))}
        </div>
      </div>
    </article>
  );
}

// ============================================
// Main Component
// ============================================
export const ChangelogPage = () => {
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
          background: white;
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
          font-family: 'Inter Variable', 'Inter', 'PingFang HK', 'PingFang TC', 'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK TC', 'Noto Sans CJK SC', 'Noto Sans TC', 'Noto Sans SC', 'Microsoft JhengHei', 'Microsoft YaHei', system-ui, -apple-system, sans-serif;
          color: #18181b;
        }

        /* ============================================
           Header
           ============================================ */
        .changelog-header {
          margin-top: 64px;
          margin-bottom: 80px;
        }

        .changelog-title {
          font-size: 72px;
          font-weight: 400;
          letter-spacing: -0.05em;
          color: #18181b;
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
          border-bottom: 1px solid #e8e6e1;
        }

        .release:last-child {
          margin-bottom: 0;
          border-bottom: none;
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
          font-size: 14px;
          color: #a1a1aa;
        }

        .release-version {
          font-family: 'SF Mono', 'Fira Code', monospace;
          font-size: 14px;
          font-weight: 500;
          color: #18181b;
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
          font-size: 11px;
          color: #71717a;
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
          font-size: 48px;
          font-weight: 400;
          letter-spacing: -0.05em;
          color: #18181b;
          margin: 0;
        }

        .release-link {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          font-size: 14px;
          font-weight: 500;
          color: #18181b;
          text-decoration: none;
          padding: 6px 14px;
          border: 1px solid #e4e4e7;
          border-radius: 100px;
          transition: background-color 0.2s, border-color 0.2s, transform 0.2s;
        }

        .release-link:hover {
          background-color: #f4f4f5;
          border-color: #d4d4d8;
          transform: translateY(-1px);
        }

        .release-link-arrow {
          font-family: monospace;
          transition: transform 0.2s;
        }

        .release-link:hover .release-link-arrow {
          transform: translateX(2px);
        }

        .release-description {
          font-size: 20px;
          line-height: 1.7;
          color: #71717a;
          margin-bottom: 32px;
          max-width: 640px;
        }

        /* ============================================
           Accordion
           ============================================ */
        .changes-container {
          border-top: 1px solid #e8e6e1;
        }

        .accordion {
          border-bottom: 1px solid #e8e6e1;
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
          font-size: 17px;
          font-weight: 500;
          color: #18181b;
        }

        .accordion-count {
          color: #a1a1aa;
          font-weight: 400;
          margin-left: 6px;
        }

        .accordion-icon {
          display: flex;
          align-items: center;
          color: #a1a1aa;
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
          font-size: 17px;
          font-weight: 600;
          color: #18181b;
          margin: 0;
        }

        .change-description {
          font-size: 17px;
          line-height: 1.7;
          color: #71717a;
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
          border-top: 1px solid #e8e6e1;
          color: #999999;
          font-size: 14px;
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

          .changelog-title {
            font-size: 36px;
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
            border-bottom: 1px solid #e8e6e1;
          }

          .release-tags {
            flex-direction: row;
            flex-wrap: wrap;
            align-items: center;
            margin-top: 0;
          }

          .release-title {
            font-size: 24px;
          }

          .release-description {
            font-size: 16px;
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
  );
};
