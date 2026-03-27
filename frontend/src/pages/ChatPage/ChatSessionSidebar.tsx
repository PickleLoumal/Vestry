import { useCallback, useEffect, useMemo, useState } from 'react';
import { endOfMonth, format, startOfMonth } from 'date-fns';
import { Pencil, Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { customFetch } from '@/shared/api';
import { motion } from 'framer-motion';
import { useTransactionsList } from '@/components/transactions/api';
import { Calendar } from '@/components/ui/calendar';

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

const RECENT_WINDOW_MS = 7 * 86400000;

function parseSessionDate(dateString: string | undefined): Date | null {
  if (!dateString) return null;
  const hasTimezone =
    dateString.endsWith('Z') ||
    dateString.includes('+') ||
    /T\d{2}:\d{2}:\d{2}[+-]/.test(dateString);
  const normalized = hasTimezone ? dateString : `${dateString}Z`;
  const d = new Date(normalized);
  return Number.isNaN(d.getTime()) ? null : d;
}

function isWithinRecentWindow(createdAt: string | undefined): boolean {
  const d = parseSessionDate(createdAt);
  if (!d) return false;
  return Date.now() - d.getTime() < RECENT_WINDOW_MS;
}

function displayLabel(session: SessionInfo): string {
  const custom = session.customTitle?.trim();
  if (custom) return custom;
  return session.preview ?? '';
}

interface SessionInfo {
  id: string;
  preview?: string;
  customTitle?: string;
  messageCount?: number;
  createdAt?: string;
}

interface SessionHistoryPreviewItem {
  query?: string;
  created_at?: string;
}

interface ChatSessionSidebarProps {
  currentSessionId: string;
  onSessionSelect: (sessionId: string) => void;
  onNewSession: () => void;
  onSessionDeleted?: (sessionId: string) => void;
  refreshTrigger?: number; // Increment to force refresh
}

export function ChatSessionSidebar({ 
  currentSessionId, 
  onSessionSelect, 
  onNewSession,
  onSessionDeleted,
  refreshTrigger = 0
}: ChatSessionSidebarProps) {
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [editingSessionId, setEditingSessionId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState('');
  const [sidebarCalendarDate, setSidebarCalendarDate] = useState<Date | undefined>(
    () => new Date()
  );
  const [calendarMonth, setCalendarMonth] = useState(() => startOfMonth(new Date()));

  const monthRange = useMemo(
    () => ({
      start: format(startOfMonth(calendarMonth), 'yyyy-MM-dd'),
      end: format(endOfMonth(calendarMonth), 'yyyy-MM-dd'),
    }),
    [calendarMonth]
  );

  const { data: monthTransactions } = useTransactionsList({
    page: 1,
    limit: 500,
    startDate: monthRange.start,
    endDate: monthRange.end,
  });

  const dayBalances = useMemo(() => {
    const map: Record<string, { income: number; expense: number }> = {};
    for (const tx of monthTransactions?.transactions ?? []) {
      if (tx.type !== 'income' && tx.type !== 'expense') continue;
      const key = tx.date.slice(0, 10);
      if (!map[key]) map[key] = { income: 0, expense: 0 };
      const amt = tx.amount_base ?? tx.amount;
      if (tx.type === 'income') map[key].income += amt;
      else map[key].expense += amt;
    }
    return map;
  }, [monthTransactions?.transactions]);

  useEffect(() => {
    const fetchSessions = async () => {
      try {
        const sessionIds = await customFetch<string[]>(
          '/agents/sessions?limit=2000'
        );

        let titleMap: Record<string, string> = {};
        if (sessionIds.length > 0) {
          try {
            const titleRes = await customFetch<{ titles: Record<string, string> }>(
              '/agents/session-titles',
              {
                method: 'POST',
                body: { session_ids: sessionIds },
              }
            );
            titleMap = titleRes.titles ?? {};
          } catch {
            // non-fatal
          }
        }

        const sessionsWithPreviews = await Promise.all(
          sessionIds.map(async (id) => {
            try {
              const history = await customFetch<SessionHistoryPreviewItem[]>(
                `/agents/sessions/${id}/history?limit=1`
              );
              return {
                id,
                preview: history[0]?.query?.slice(0, 200) || 'Empty session',
                customTitle: titleMap[id],
                messageCount: history.length,
                createdAt: history[0]?.created_at,
              };
            } catch {
              // Ignore preview fetch errors
            }
            return {
              id,
              preview: 'Session ' + id.slice(0, 8),
              customTitle: titleMap[id],
            };
          })
        );
        
        const sortedSessions = sessionsWithPreviews.sort((a, b) => {
          if (!a.createdAt && !b.createdAt) return 0;
          if (!a.createdAt) return 1;
          if (!b.createdAt) return -1;
          return new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime();
        });
        
        setSessions(sortedSessions);
      } catch (error) {
        console.error('Failed to fetch sessions:', error);
      } finally {
        setIsLoading(false);
      }
    };

    fetchSessions();
  }, [currentSessionId, refreshTrigger]);

  const beginRename = useCallback((session: SessionInfo) => {
    setEditingSessionId(session.id);
    setRenameDraft(displayLabel(session));
  }, []);

  const cancelRename = useCallback(() => {
    setEditingSessionId(null);
    setRenameDraft('');
  }, []);

  const commitRename = useCallback(async () => {
    if (!editingSessionId) return;
    const next = renameDraft.trim();
    if (!next) {
      cancelRename();
      return;
    }
    try {
      await customFetch(`/agents/sessions/${editingSessionId}`, {
        method: 'PATCH',
        body: { title: next.slice(0, 200) },
      });
      setSessions((prev) =>
        prev.map((s) =>
          s.id === editingSessionId ? { ...s, customTitle: next.slice(0, 200) } : s
        )
      );
    } catch (e) {
      console.error('Failed to rename session:', e);
    } finally {
      cancelRename();
    }
  }, [editingSessionId, renameDraft, cancelRename]);

  const removeSession = useCallback(
    async (sessionId: string) => {
      if (
        !window.confirm(
          'Delete this chat and its history? This cannot be undone.'
        )
      ) {
        return;
      }
      try {
        await customFetch(`/agents/sessions/${sessionId}`, { method: 'DELETE' });
        setSessions((prev) => prev.filter((s) => s.id !== sessionId));
        onSessionDeleted?.(sessionId);
      } catch (e) {
        console.error('Failed to delete session:', e);
      }
    },
    [onSessionDeleted]
  );

  const filteredSessions = sessions.filter((s) => {
    const q = searchQuery.toLowerCase();
    return (
      displayLabel(s).toLowerCase().includes(q) ||
      s.preview?.toLowerCase().includes(q) ||
      s.id.toLowerCase().includes(q)
    );
  });

  const { recentSessions, previousSessions } = useMemo(() => {
    const recent: SessionInfo[] = [];
    const previous: SessionInfo[] = [];
    for (const s of filteredSessions) {
      if (isWithinRecentWindow(s.createdAt)) recent.push(s);
      else previous.push(s);
    }
    return { recentSessions: recent, previousSessions: previous };
  }, [filteredSessions]);

  const renderSessionRow = (session: SessionInfo) => {
    const isEditing = editingSessionId === session.id;

    return (
      <div
        key={session.id}
        className={cn(
          'group relative flex items-stretch min-h-[48px]',
          session.id === currentSessionId ? 'bg-zinc-50' : 'hover:bg-zinc-50/50'
        )}
      >
        {isEditing ? (
          <div className="flex-1 px-6 py-2 flex items-center gap-2">
            <input
              className="w-full bg-white border border-zinc-200 rounded-sm px-2 py-1.5 text-[13px] text-zinc-900 outline-none focus:border-zinc-400"
              value={renameDraft}
              autoFocus
              maxLength={200}
              aria-label="Session name"
              onChange={(e) => setRenameDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  void commitRename();
                }
                if (e.key === 'Escape') {
                  e.preventDefault();
                  cancelRename();
                }
              }}
            />
          </div>
        ) : (
          <button
            type="button"
            onClick={() => onSessionSelect(session.id)}
            className="flex-1 text-left px-6 py-3 min-w-0 transition-all duration-200"
          >
            <div className="w-full flex items-baseline justify-between gap-3">
              <p
                className={cn(
                  'text-[13px] leading-snug truncate tracking-[-0.01em] font-normal transition-colors flex-1',
                  session.id === currentSessionId
                    ? 'text-zinc-900'
                    : 'text-zinc-500 group-hover:text-zinc-700'
                )}
              >
                {displayLabel(session)}
              </p>

              <span
                className={cn(
                  'text-[10px] tracking-tight transition-colors shrink-0',
                  session.id === currentSessionId
                    ? 'text-zinc-400'
                    : 'text-zinc-300 group-hover:text-zinc-400'
                )}
              >
                {formatRelativeTime(session.createdAt)}
              </span>
            </div>

            {/* Hover action overlay — absolutely positioned, wide gradient fade */}
            <div
              className={cn(
                'absolute inset-y-0 right-0 flex items-center gap-1 pr-3 pl-12',
                'opacity-0 group-hover:opacity-100 focus-within:opacity-100',
                'transition-opacity duration-150',
                session.id === currentSessionId
                  ? 'bg-gradient-to-l from-zinc-50 via-zinc-50/95 via-60% to-transparent'
                  : 'bg-gradient-to-l from-white via-white/95 via-60% to-transparent',
              )}
            >
              <span
                role="button"
                tabIndex={0}
                className="p-1 text-zinc-300 hover:text-zinc-500 cursor-pointer transition-colors"
                aria-label="Rename session"
                onMouseDown={(e) => e.preventDefault()}
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  beginRename(session);
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    e.stopPropagation();
                    beginRename(session);
                  }
                }}
              >
                <Pencil className="w-3 h-3" strokeWidth={1.5} />
              </span>
              <span
                role="button"
                tabIndex={0}
                className="p-1 text-zinc-300 hover:text-red-400 cursor-pointer transition-colors"
                aria-label="Delete session"
                onMouseDown={(e) => e.preventDefault()}
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  void removeSession(session.id);
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    e.stopPropagation();
                    void removeSession(session.id);
                  }
                }}
              >
                <Trash2 className="w-3 h-3" strokeWidth={1.5} />
              </span>
            </div>
          </button>
        )}

        {!isEditing && session.id === currentSessionId && (
          <motion.div
            layoutId="active-indicator"
            className="absolute left-0 top-0 bottom-0 w-[2px] bg-zinc-900 pointer-events-none"
          />
        )}
      </div>
    );
  };

  return (
    <div className="h-full flex flex-col bg-white">
      {/* Header */}
      <div className="pt-8 pb-4 px-6 flex flex-col gap-6">
        <Calendar
          mode="single"
          month={calendarMonth}
          onMonthChange={setCalendarMonth}
          selected={sidebarCalendarDate}
          onSelect={(d) => {
            setSidebarCalendarDate(d);
            if (d) setCalendarMonth(startOfMonth(d));
          }}
          dayBalances={dayBalances}
          captionLayout="dropdown"
          className="rounded-sm border border-zinc-100 [--cell-size:2.75rem]"
          classNames={{ root: 'w-full' }}
        />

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
        <div className="flex flex-col gap-0.5 pt-2">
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
              {recentSessions.length > 0 && (
                <div className="flex flex-col">
                  <div className="px-6 pt-3 pb-1 text-[10px] font-medium text-zinc-400 tracking-[-0.01em]">
                    Recent
                  </div>
                  {recentSessions.map(renderSessionRow)}
                </div>
              )}
              {previousSessions.length > 0 && (
                <div className="flex flex-col">
                  <div
                    className={cn(
                      'px-6 pb-1 text-[10px] font-medium text-zinc-400 tracking-[-0.01em]',
                      recentSessions.length > 0 ? 'pt-5' : 'pt-3'
                    )}
                  >
                    Previous
                  </div>
                  {previousSessions.map(renderSessionRow)}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
      
      {/* Footer */}
      <div className="px-6 py-6 border-t border-zinc-50/50 mt-auto">
        <div className="flex items-center justify-between text-[10px] text-zinc-300 font-mono tracking-tight">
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
