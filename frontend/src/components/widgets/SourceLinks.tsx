import React from 'react'
import { ExternalLink } from 'lucide-react';

interface SourceLinksProps {
  title?: string
  urls: string[]
}

interface SourceItem {
  url: string
  domain: string
  favicon: string
  initial: string
}

/**
 * SourceLinks - Displays source URLs with stacked favicon icons (OpenAI-style).
 * 
 * Used for showing references from Scout web search results.
 */
export const SourceLinks: React.FC<SourceLinksProps> = ({
  urls,
}) => {
  if (!urls || urls.length === 0) {
    return null
  }

  // Parse URLs into source items with favicons
  const sources: SourceItem[] = urls
    .filter(url => url && url.startsWith('http'))
    .map(url => {
      try {
        const domain = new URL(url).hostname.replace('www.', '')
        return {
          url,
          domain,
          favicon: `https://www.google.com/s2/favicons?domain=${domain}&sz=32`,
          initial: domain.charAt(0).toUpperCase(),
        }
      } catch {
        return null
      }
    })
    .filter((s): s is SourceItem => s !== null)
    .filter((s, i, arr) => arr.findIndex(x => x.domain === s.domain) === i) // unique by domain
    .slice(0, 5) // max 5 visible

  if (sources.length === 0) return null

  const totalCount = urls.filter(url => url && url.startsWith('http')).length

  return (
    <div className="flex items-center gap-2 group cursor-pointer">
      {/* Stacked source icons */}
      <div className="flex items-center">
        {sources.map((source, i) => (
          <a
            key={source.domain}
            href={source.url}
            target="_blank"
            rel="noopener noreferrer"
            className="w-6 h-6 rounded-full bg-white border border-[#E6E6E6] flex items-center justify-center overflow-hidden shadow-sm hover:z-10 hover:scale-110 transition-transform"
            style={{ 
              marginLeft: i > 0 ? '-8px' : '0',
              zIndex: sources.length - i,
            }}
            title={source.domain}
          >
            <img
              src={source.favicon}
              alt={source.domain}
              className="w-4 h-4"
              onError={(e) => {
                // Fallback to initial letter if favicon fails
                (e.target as HTMLImageElement).style.display = 'none';
                const sibling = (e.target as HTMLImageElement).nextElementSibling;
                if (sibling) sibling.classList.remove('hidden');
              }}
            />
            <span className="hidden text-[9px] font-bold text-[#666]">{source.initial}</span>
          </a>
        ))}
      </div>
      
      {/* Sources count */}
      <span className="text-[10px] font-medium text-[#888] group-hover:text-black transition-colors">
        {totalCount} sources
      </span>
      
      {/* Expand icon on hover */}
      <ExternalLink size={10} className="text-[#CCC] group-hover:text-[#888] transition-colors" />
    </div>
  )
}

