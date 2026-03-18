import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { ResultChunk } from '@/shared/api/streaming';

const apiMocks = vi.hoisted(() => ({
  customFetch: vi.fn(),
  streamAgentChat: vi.fn(),
}));

vi.mock('@/shared/api', () => ({
  customFetch: apiMocks.customFetch,
  streamAgentChat: apiMocks.streamAgentChat,
}));

vi.mock('./ChatInput', () => ({
  ChatInput: ({
    input,
    setInput,
    handleSend,
    isProcessing,
  }: {
    input: string;
    setInput: (value: string) => void;
    handleSend: () => void;
    isProcessing: boolean;
  }) => (
    <div>
      <input
        aria-label="chat-input"
        value={input}
        onChange={(event) => setInput((event.target as HTMLInputElement).value)}
      />
      <button type="button" aria-label="send" onClick={handleSend}>
        send
      </button>
      <span data-testid="processing-state">{String(isProcessing)}</span>
    </div>
  ),
}));

vi.mock('./ChatSessionSidebar', () => ({
  ChatSessionSidebar: ({
    currentSessionId,
    onSessionSelect,
    onNewSession,
  }: {
    currentSessionId: string;
    onSessionSelect: (sessionId: string) => void;
    onNewSession: () => void;
  }) => (
    <div>
      <button type="button" onClick={() => onSessionSelect('session-b')}>
        switch-session
      </button>
      <button type="button" onClick={onNewSession}>
        new-session
      </button>
      <span data-testid="current-session">{currentSessionId}</span>
    </div>
  ),
}));

vi.mock('./TranscriptRow', () => ({
  TranscriptRow: ({
    msg,
  }: {
    msg: {
      id: number;
      content: string;
    };
  }) => <div data-testid={`message-${msg.id}`}>{msg.content}</div>,
}));

vi.mock('./WealthSidebar', () => ({
  WealthSidebar: () => <div data-testid="wealth-sidebar" />,
}));

vi.mock('@/components/ui/GradualBlur', () => ({
  default: () => <div data-testid="gradual-blur" />,
}));

vi.mock('framer-motion', () => {
  const motion = new Proxy(
    {},
    {
      get: () =>
        ({ children, ...props }: { children?: ReactNode }) => (
          <div {...props}>{children}</div>
        ),
    }
  );

  return {
    motion,
    AnimatePresence: ({ children }: { children?: ReactNode }) => <>{children}</>,
  };
});

import ChatPage from './ChatPage';

type StreamCall = {
  signal?: AbortSignal;
  onResult?: (chunk: ResultChunk) => void;
};

const streamCalls: StreamCall[] = [];

const buildResultChunk = (markdown: string): ResultChunk => ({
  type: 'result',
  markdown,
  source_urls: [],
  formulas: {},
  references: [],
});

const sendMessage = (message: string) => {
  fireEvent.change(screen.getByLabelText('chat-input'), {
    target: { value: message },
  });
  fireEvent.click(screen.getByRole('button', { name: 'send' }));
};

describe('ChatPage stream cancellation', () => {
  beforeEach(() => {
    streamCalls.length = 0;
    localStorage.clear();

    vi.spyOn(console, 'log').mockImplementation(() => {});
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    vi.spyOn(console, 'error').mockImplementation(() => {});

    apiMocks.customFetch.mockReset();
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/provider') {
        return Promise.resolve({ provider: 'xai', model: 'test-model' });
      }

      if (url === '/quant/deepscan') {
        return Promise.resolve({});
      }

      if (url.startsWith('/agents/sessions/') && url.endsWith('/history')) {
        return Promise.resolve([]);
      }

      return Promise.resolve([]);
    });

    apiMocks.streamAgentChat.mockReset();
    apiMocks.streamAgentChat.mockImplementation((options: StreamCall) => {
      streamCalls.push(options);

      return new Promise<void>((_, reject) => {
        if (!options.signal) {
          reject(new Error('Missing abort signal'));
          return;
        }

        if (options.signal.aborted) {
          reject(new DOMException('Aborted', 'AbortError'));
          return;
        }

        const handleAbort = () => {
          options.signal?.removeEventListener('abort', handleAbort);
          reject(new DOMException('Aborted', 'AbortError'));
        };

        options.signal.addEventListener('abort', handleAbort, { once: true });
      });
    });
  });

  it('aborts the previous stream before starting a new request', async () => {
    render(<ChatPage />);

    sendMessage('first question');

    await waitFor(() => {
      expect(streamCalls).toHaveLength(1);
    });

    const firstSignal = streamCalls[0].signal;

    sendMessage('second question');

    await waitFor(() => {
      expect(streamCalls).toHaveLength(2);
      expect(firstSignal?.aborted).toBe(true);
    });
  });

  it('aborts the active stream on session switch and ignores stale callbacks', async () => {
    render(<ChatPage />);

    sendMessage('first question');

    await waitFor(() => {
      expect(streamCalls).toHaveLength(1);
    });

    const firstCall = streamCalls[0];

    fireEvent.click(screen.getByRole('button', { name: 'switch-session' }));

    await waitFor(() => {
      expect(firstCall.signal?.aborted).toBe(true);
    });

    sendMessage('second question');

    await waitFor(() => {
      expect(streamCalls).toHaveLength(2);
    });

    act(() => {
      firstCall.onResult?.(buildResultChunk('stale result'));
    });

    expect(screen.queryByText('stale result')).not.toBeInTheDocument();
    expect(screen.queryByText(/Error:/)).not.toBeInTheDocument();
  });

  it('aborts the active stream when the component unmounts', async () => {
    const { unmount } = render(<ChatPage />);

    sendMessage('first question');

    await waitFor(() => {
      expect(streamCalls).toHaveLength(1);
    });

    const firstSignal = streamCalls[0].signal;

    unmount();

    await waitFor(() => {
      expect(firstSignal?.aborted).toBe(true);
    });
  });
});
