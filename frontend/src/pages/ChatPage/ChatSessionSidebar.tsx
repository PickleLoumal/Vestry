import { useEffect, useState } from 'react';
import { PlusIcon, ClockIcon, SearchIcon } from '@/components/ui/Icons';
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
      <div className="p-8 space-y-6">
        <button
          onClick={onNewSession}
          aria-label="Start new chat session"
          className="w-full flex items-center justify-center gap-2.5 px-4 py-3 bg-zinc-900 text-white text-[12px] font-medium hover:bg-black transition-all rounded-sm active:scale-[0.98]"
        >
          <PlusIcon className="w-3 h-3" aria-hidden="true" />
          New Chat
        </button>

        <div className="relative group">
          <SearchIcon className="absolute left-0 top-1/2 -translate-y-1/2 w-3 h-3 text-zinc-400 group-focus-within:text-zinc-900 transition-colors" />
          <input 
            type="text"
            placeholder="Search…"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full bg-transparent border-b border-zinc-100 rounded-none pl-6 pr-0 py-2 text-[12px] outline-none focus:border-zinc-400 transition-all placeholder:text-zinc-400 font-normal tracking-normal"
          />
        </div>
      </div>

      {/* Session List */}
      <div className="flex-1 overflow-y-auto scrollbar-hide px-4">
        <div className="px-4 py-2 text-[11px] font-medium text-zinc-500 flex items-center justify-between">
          <span>History</span>
          <span className="tabular-nums opacity-50">{filteredSessions.length}</span>
        </div>
        
        <div className="mt-2">
          {isLoading ? (
            Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="h-10 border-b border-zinc-50 animate-pulse mx-4" />
            ))
          ) : filteredSessions.length === 0 ? (
            <div className="px-6 py-12 text-center">
              <p className="text-[11px] text-zinc-300">No sessions found</p>
            </div>
          ) : (
            <div className="divide-y divide-zinc-50">
              {filteredSessions.map((session) => (
                <button
                  key={session.id}
                  onClick={() => onSessionSelect(session.id)}
                  className={cn(
                    "w-full text-left px-4 py-4 transition-all duration-300 group relative",
                    session.id === currentSessionId 
                      ? "bg-white" 
                      : "hover:bg-zinc-50/30"
                  )}
                >
                  <div className="flex items-start gap-3">
                    <div className="flex-1 min-w-0">
                      <p className={cn(
                        "text-[13px] leading-snug truncate tracking-normal transition-colors font-normal",
                        session.id === currentSessionId 
                          ? "text-zinc-900" 
                          : "text-zinc-500 group-hover:text-zinc-700"
                      )}>
                        {session.preview}
                      </p>
                      <div className="flex items-center gap-2 mt-1.5 opacity-60 group-hover:opacity-90 transition-opacity">
                        <span className="text-[11px] text-zinc-400">
                          {formatRelativeTime(session.createdAt)}
                        </span>
                      </div>
                    </div>
                  </div>
                  
                  {session.id === currentSessionId && (
                    <motion.div 
                      layoutId="active-indicator"
                      className="absolute left-0 top-4 bottom-4 w-[1.5px] bg-zinc-900"
                    />
                  )}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
      
      {/* Footer */}
      <div className="p-8 border-t border-zinc-50">
        <div className="flex items-center justify-between text-[11px] text-zinc-400 font-medium">
          <div className="flex items-center gap-2">
            <ClockIcon className="w-3 h-3" aria-hidden="true" />
            <span>Secure</span>
          </div>
          <span className="opacity-60">v4.2</span>
        </div>
      </div>
    </div>
  );
}
