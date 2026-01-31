import { ExternalLink } from 'lucide-react';
import type { SourceItem } from './types';

interface SourcesStackProps {
  citations: string[];
}

export const SourcesStack = ({ citations }: SourcesStackProps) => {
  // Extract unique domains from citation URLs
  const sources: SourceItem[] = citations
    .filter(url => url && url.startsWith('http'))
    .map(url => {
      try {
        const domain = new URL(url).hostname.replace('www.', '');
        return {
          url,
          domain,
          favicon: `https://www.google.com/s2/favicons?domain=${domain}&sz=32`,
          initial: domain.charAt(0).toUpperCase(),
        };
      } catch {
        return null;
      }
    })
    .filter((s): s is SourceItem => s !== null)
    .filter((s, i, arr) => arr.findIndex(x => x.domain === s.domain) === i) // unique by domain
    .slice(0, 5); // max 5 visible

  if (sources.length === 0) return null;

  return (
    <div className="flex items-center gap-2 group cursor-pointer">
      {/* Stacked source icons */}
      <div className="flex items-center">
        {sources.map((source, i) => (
          <div
            key={source.domain}
            className="w-6 h-6 rounded-full bg-white border border-[#D3C7AD]/30 flex items-center justify-center overflow-hidden shadow-sm hover:z-10 hover:scale-110 transition-transform"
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
                (e.target as HTMLImageElement).nextElementSibling?.classList.remove('hidden');
              }}
            />
            <span className="hidden text-[9px] font-bold text-[#28374A]/60">{source.initial}</span>
          </div>
        ))}
      </div>
      
      {/* Sources count */}
      <span className="text-[10px] font-medium text-[#28374A]/40 group-hover:text-[#28374A] transition-colors">
        {citations.filter(url => url && url.startsWith('http')).length} sources
      </span>
      
      {/* Expand icon on hover */}
      <ExternalLink size={10} className="text-[#D3C7AD] group-hover:text-[#28374A]/40 transition-colors" />
    </div>
  );
};

