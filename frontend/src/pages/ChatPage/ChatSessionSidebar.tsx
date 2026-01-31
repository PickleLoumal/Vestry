import { useEffect, useState } from 'react';
import { PlusIcon, ClockIcon, SearchIcon } from '@/components/ui/Icons';
import { cn } from '@/lib/utils';
import { motion } from 'framer-motion';

interface SessionInfo {
  id: string;
  preview?: string;
  messageCount?: number;
}

interface ChatSessionSidebarProps {
  currentSessionId: string;
  onSessionSelect: (sessionId: string) => void;
  onNewSession: () => void;
}

export function ChatSessionSidebar({ 
  currentSessionId, 
  onSessionSelect, 
  onNewSession 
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
          
          const sessionsWithPreviews = await Promise.all(
            sessionIds.slice(0, 15).map(async (id) => {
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
                  };
                }
              } catch {
                // Ignore preview fetch errors
              }
              return { id, preview: 'Session ' + id.slice(0, 8) };
            })
          );
          
          setSessions(sessionsWithPreviews);
        }
      } catch (error) {
        console.error('Failed to fetch sessions:', error);
      } finally {
        setIsLoading(false);
      }
    };

    fetchSessions();
  }, [currentSessionId]);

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
                      <div className="flex items-center gap-2 mt-1 opacity-60 group-hover:opacity-90 transition-opacity">
                        <span className="text-[10px] text-zinc-400 font-medium">
                          {session.id.slice(0, 8)}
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
