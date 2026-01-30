import { useEffect, useState } from 'react';
import { Plus, MessageSquare, Clock } from 'lucide-react';
import { cn } from '@/lib/utils';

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
  const [sessions, setSessions] = useState<string[]>([]);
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
          const data = await response.json();
          setSessions(data);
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
    <div className="w-64 flex-shrink-0 border-r border-zinc-100 bg-zinc-50/30 flex flex-col h-[calc(100vh-48px)] sticky top-[48px]">
      <div className="p-4 border-b border-zinc-100">
        <button
          onClick={onNewSession}
          className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-zinc-900 text-white text-xs uppercase tracking-wider font-medium hover:bg-zinc-800 transition-colors rounded-sm"
        >
          <Plus className="w-3 h-3" />
          New Session
        </button>
      </div>

      <div className="flex-1 overflow-y-auto py-2">
        <div className="px-4 py-2 text-[10px] uppercase tracking-widest text-zinc-400 font-medium">
          Recent
        </div>
        
        {isLoading ? (
          <div className="px-4 py-2 text-xs text-zinc-400 italic">Loading...</div>
        ) : sessions.length === 0 ? (
          <div className="px-4 py-2 text-xs text-zinc-400 italic">No history yet</div>
        ) : (
          <div className="space-y-0.5">
            {sessions.map((sessionId) => (
              <button
                key={sessionId}
                onClick={() => onSessionSelect(sessionId)}
                className={cn(
                  "w-full text-left px-4 py-3 text-xs flex items-center gap-3 transition-colors",
                  sessionId === currentSessionId 
                    ? "bg-white border-l-2 border-zinc-900 text-zinc-900 font-medium shadow-sm" 
                    : "text-zinc-500 hover:bg-zinc-100/50 hover:text-zinc-900 border-l-2 border-transparent"
                )}
              >
                <MessageSquare className="w-3 h-3 opacity-50 flex-shrink-0" />
                <span className="truncate font-mono opacity-80">
                  {sessionId.slice(0, 8)}...
                </span>
              </button>
            ))}
          </div>
        )}
      </div>
      
      <div className="p-4 border-t border-zinc-100 text-[10px] text-zinc-400 text-center">
        <div className="flex items-center justify-center gap-1.5">
          <Clock className="w-3 h-3" />
          <span>History stored in pgvector</span>
        </div>
      </div>
    </div>
  );
}
