import { useEffect, useState } from 'react';
import { Plus, MessageSquare, Clock } from 'lucide-react';
import { cn } from '@/lib/utils';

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
          
          // Fetch preview for each session (first query)
          const sessionsWithPreviews = await Promise.all(
            sessionIds.slice(0, 10).map(async (id) => {
              try {
                const historyRes = await fetch(
                  `http://127.0.0.1:8000/agents/sessions/${id}/history?limit=1`,
                  { headers: { 'Authorization': 'Bearer dev-token' } }
                );
                if (historyRes.ok) {
                  const history = await historyRes.json();
                  return {
                    id,
                    preview: history[0]?.query?.slice(0, 40) || 'Empty session',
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
  }, [currentSessionId]); // Refresh when session changes

  return (
    <div className="h-full flex flex-col bg-zinc-50/30">
      {/* Header */}
      <div className="p-6 border-b border-zinc-100 flex-shrink-0">
        <button
          onClick={onNewSession}
          aria-label="Start new chat session"
          className="w-full flex items-center justify-center gap-2.5 px-4 py-3 bg-zinc-900 text-white text-[10px] uppercase tracking-[0.15em] font-bold hover:bg-zinc-800 transition-colors rounded-md focus-visible:ring-2 focus-visible:ring-zinc-900 focus-visible:ring-offset-2"
        >
          <Plus className="w-3.5 h-3.5" aria-hidden="true" />
          New Session
        </button>
      </div>

      {/* Session List */}
      <div className="flex-1 overflow-y-auto">
        <div className="px-6 py-4 text-[9px] uppercase tracking-[0.2em] text-zinc-400 font-bold">
          History
        </div>
        
        {isLoading ? (
          <div className="px-6 py-3 text-xs text-zinc-400">Loading…</div>
        ) : sessions.length === 0 ? (
          <div className="px-6 py-8 text-center">
            <MessageSquare className="w-8 h-8 text-zinc-200 mx-auto mb-3" aria-hidden="true" />
            <p className="text-xs text-zinc-400">No conversations yet</p>
            <p className="text-[10px] text-zinc-300 mt-1">Start a new session above</p>
          </div>
        ) : (
          <div className="space-y-1 px-2">
            {sessions.map((session) => (
              <button
                key={session.id}
                onClick={() => onSessionSelect(session.id)}
                aria-label={`Open session: ${session.preview}`}
                className={cn(
                  "w-full text-left px-4 py-3.5 rounded-lg transition-all duration-200",
                  session.id === currentSessionId 
                    ? "bg-white shadow-sm border border-zinc-200" 
                    : "hover:bg-white/60 border border-transparent"
                )}
              >
                <div className="flex items-start gap-3">
                  <MessageSquare 
                    className={cn(
                      "w-3.5 h-3.5 mt-0.5 flex-shrink-0 transition-colors",
                      session.id === currentSessionId ? "text-zinc-900" : "text-zinc-300"
                    )} 
                    aria-hidden="true"
                  />
                  <div className="flex-1 min-w-0">
                    <p className={cn(
                      "text-[11px] leading-relaxed truncate",
                      session.id === currentSessionId 
                        ? "text-zinc-900 font-medium" 
                        : "text-zinc-600"
                    )}>
                      {session.preview}
                    </p>
                    <p className="text-[9px] text-zinc-400 font-mono mt-1">
                      {session.id.slice(0, 8)}
                    </p>
                  </div>
                </div>
              </button>
            ))}
          </div>
        )}
      </div>
      
      {/* Footer */}
      <div className="p-4 border-t border-zinc-100">
        <div className="flex items-center justify-center gap-1.5 text-[9px] text-zinc-400">
          <Clock className="w-3 h-3" aria-hidden="true" />
          <span>Stored in pgvector</span>
        </div>
      </div>
    </div>
  );
}
