import { createElement, useEffect, useRef } from 'react';
import type { CSSProperties, ReactElement } from 'react';
import { createDotFrame } from './frame.js';
import type { DotFrameHandle, DotFrameOptions } from './contracts.js';

export type DotSurfaceProps = DotFrameOptions & {
  className?: string;
  style?: CSSProperties;
  onMount?: (handle: DotFrameHandle) => void;
};
/** Host React owns this neutral container; recovered React owns every product descendant. */
export function DotSurface({ runtimeUrl, options, transport, title, onEvent, onMount, className, style }: DotSurfaceProps): ReactElement {
  const container = useRef<HTMLDivElement>(null);
  const mounted = useRef<DotFrameHandle | null>(null);
  const callbacks = useRef({ onEvent, onMount });
  callbacks.current = { onEvent, onMount };
  const initialOptions = useRef(options);
  initialOptions.current = options;
  useEffect(() => {
    if (!container.current) return;
    let disposed = false;
    const handle = createDotFrame(container.current, { runtimeUrl, transport, title,
      options: initialOptions.current, onEvent: event => callbacks.current.onEvent?.(event) });
    mounted.current = handle;
    void handle.ready.then(() => { if (!disposed) callbacks.current.onMount?.(handle); }).catch(() => {});
    return () => { disposed = true; mounted.current = null; handle.destroy(); };
  }, [runtimeUrl, transport, title, options.roomId, options.accountUserId, options.mode, options.locale, options.name]);
  useEffect(() => {
    const handle = mounted.current;
    if (handle) void handle.update({ colorMode: options.colorMode, active: options.active, character: options.character }).catch(() => {});
  }, [options.colorMode, options.active, options.character]);
  return createElement('div', { ref: container, className, style: { height: '100%', minHeight: 0, ...style } });
}
export function DotChat(props: Omit<DotSurfaceProps, 'options' | 'transport'> & { options: Omit<DotSurfaceProps['options'], 'mode'>; transport: NonNullable<DotSurfaceProps['transport']> }) {
  return createElement(DotSurface, { ...props, options: { ...props.options, mode: 'chat' } });
}
export function DotCharacter(props: Omit<DotSurfaceProps, 'options' | 'transport'> & { options: Omit<DotSurfaceProps['options'], 'mode'> }) {
  return createElement(DotSurface, { ...props, options: { ...props.options, mode: 'character' } });
}
