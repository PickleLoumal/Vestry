import { useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { motion } from 'framer-motion';

const formatRelativeTime = (dateString: string | undefined): string => {
  if (!dateString) return '';
  
  // Ensure timestamp is treated as UTC if no timezone specified
  const hasTimezone = dateString.endsWith('Z') || dateString.includes('+') || /T\d{2}:\d{2}:\d{2}[+-]/.test(dateString);
  const normalizedDate = hasTimezone ? dateString : `${dateString}Z`;
  
  const date = new Date(normalizedDate);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffMins = Math.floor(diffMs / 60000);
  const diffHours = Math.floor(diffMs / 3600000);
  const diffDays = Math.floor(diffMs / 86400000);
  
  if (diffMins < 1) return 'Just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  if (diffHours < 24) return `${diffHours}h ago`;
  if (diffDays < 7) return `${diffDays}d ago`;
  
  // Format as date for older items
  return date.toLocaleDateString('en-US', { 
    month: 'short', 
    day: 'numeric',
    year: date.getFullYear() !== now.getFullYear() ? 'numeric' : undefined
  });
};

interface SessionInfo {
  id: string;
  preview?: string;
  messageCount?: number;
  createdAt?: string;
}

interface ChatSessionSidebarProps {
  currentSessionId: string;
  onSessionSelect: (sessionId: string) => void;
  onNewSession: () => void;
  refreshTrigger?: number; // Increment to force refresh
}

export function ChatSessionSidebar({ 
  currentSessionId, 
  onSessionSelect, 
  onNewSession,
  refreshTrigger = 0
}: ChatSessionSidebarProps) {
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');

  useEffect(() => {
    const fetchSessions = async () => {
      try {
        const response = await fetch('http://127.0.0.1:8000/agents/sessions', {
          headers: {
            'Authorization': 'Bearer dev-token'
          }
        });
        if (response.ok) {
          const sessionIds: string[] = await response.json();
          
          // Fetch previews for all sessions (up to 30 to allow proper sorting)
          const sessionsWithPreviews = await Promise.all(
            sessionIds.slice(0, 30).map(async (id) => {
              try {
                const historyRes = await fetch(
                  `http://127.0.0.1:8000/agents/sessions/${id}/history?limit=1`,
                  { headers: { 'Authorization': 'Bearer dev-token' } }
                );
                if (historyRes.ok) {
                  const history = await historyRes.json();
                  return {
                    id,
                    preview: history[0]?.query?.slice(0, 50) || 'Empty session',
                    messageCount: history.length,
                    createdAt: history[0]?.created_at,
                  };
                }
              } catch {
                // Ignore preview fetch errors
              }
              return { id, preview: 'Session ' + id.slice(0, 8) };
            })
          );
          
          // Sort by creation time (newest first), THEN slice to show top 20
          const sortedSessions = sessionsWithPreviews
            .sort((a, b) => {
              if (!a.createdAt && !b.createdAt) return 0;
              if (!a.createdAt) return 1;
              if (!b.createdAt) return -1;
              return new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime();
            })
            .slice(0, 20);
          
          setSessions(sortedSessions);
        }
      } catch (error) {
        console.error('Failed to fetch sessions:', error);
      } finally {
        setIsLoading(false);
      }
    };

    fetchSessions();
  }, [currentSessionId, refreshTrigger]);

  const filteredSessions = sessions.filter(s => 
    s.preview?.toLowerCase().includes(searchQuery.toLowerCase()) || 
    s.id.toLowerCase().includes(searchQuery.toLowerCase())
  );

  return (
    <div className="h-full flex flex-col bg-white">
      {/* Header */}
      <div className="pt-8 pb-4 px-6 space-y-6">
        {/* New Chat Action */}
        <button
          onClick={onNewSession}
          aria-label="Start new chat session"
          className="w-full flex items-center justify-center px-4 py-2 bg-white border border-zinc-200 text-zinc-900 text-[13px] font-normal hover:bg-zinc-50 transition-all rounded-sm tracking-[-0.01em]"
        >
          New Chat
        </button>

        {/* Search Action / Input */}
        <div className="relative group">
          <input 
            type="text"
            placeholder="Search"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full bg-transparent px-0 py-2 text-[13px] outline-none text-zinc-900 placeholder:text-zinc-400 transition-all font-normal tracking-[-0.01em] border-b border-zinc-100 focus:border-zinc-300"
          />
        </div>
      </div>

      {/* Session List */}
      <div className="flex-1 overflow-y-auto scrollbar-hide">
        <div className="px-6 py-2 text-[10px] font-medium text-zinc-400 flex items-center justify-between">
          <span>History</span>
          <span className="tabular-nums">{filteredSessions.length}</span>
        </div>
        
        <div className="mt-2 flex flex-col gap-0.5">
          {isLoading ? (
            Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="h-12 bg-zinc-50/50 animate-pulse mx-6 my-1 rounded-sm" />
            ))
          ) : filteredSessions.length === 0 ? (
            <div className="px-6 py-12 text-center">
              <p className="text-[12px] text-zinc-300 font-light">No sessions found</p>
            </div>
          ) : (
            <div className="flex flex-col">
              {filteredSessions.map((session) => (
                <button
                  key={session.id}
                  onClick={() => onSessionSelect(session.id)}
                  className={cn(
                    "w-full text-left px-6 py-3 transition-all duration-200 group relative",
                    session.id === currentSessionId 
                      ? "bg-zinc-50" 
                      : "hover:bg-zinc-50/50"
                  )}
                >
                  <div className="w-full flex items-baseline justify-between gap-3">
                    <p className={cn(
                      "text-[13px] leading-snug truncate tracking-[-0.01em] font-normal transition-colors flex-1",
                      session.id === currentSessionId 
                        ? "text-zinc-900" 
                        : "text-zinc-500 group-hover:text-zinc-700"
                    )}>
                      {session.preview}
                    </p>
                    
                    <span className={cn(
                      "text-[10px] tracking-tight transition-colors shrink-0",
                      session.id === currentSessionId 
                        ? "text-zinc-400" 
                        : "text-zinc-300 group-hover:text-zinc-400"
                    )}>
                      {formatRelativeTime(session.createdAt)}
                    </span>
                  </div>
                  
                  {session.id === currentSessionId && (
                    <motion.div 
                      layoutId="active-indicator"
                      className="absolute left-0 top-0 bottom-0 w-[2px] bg-zinc-900"
                    />
                  )}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
      
      {/* Footer */}
      <div className="px-6 py-6 border-t border-zinc-50/50 mt-auto">
        <div className="flex items-center justify-between text-[10px] text-zinc-300 font-mono uppercase tracking-wider">
          <div className="flex items-center gap-2">
            <div className="w-1.5 h-1.5 rounded-full bg-emerald-500/20 ring-1 ring-emerald-500/40" />
            <span>System Online</span>
          </div>
          <span className="opacity-50">v4.2</span>
        </div>
      </div>
    </div>
  );
}
