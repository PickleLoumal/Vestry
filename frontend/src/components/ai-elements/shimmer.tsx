"use client";

import { cn } from "@/lib/utils";
import type { CSSProperties, ElementType, JSX } from "react";
import { memo, useEffect, useLayoutEffect, useMemo, useRef } from "react";

// #region agent log
const _DEBUG_INGEST =
  "http://127.0.0.1:7778/ingest/23adafe9-4793-48b0-8ec0-f7b79db948ed";
const _DEBUG_SESSION = "e71a6f";

function _shimmerDebugLog(
  hypothesisId: string,
  location: string,
  message: string,
  data: Record<string, unknown>,
  runId = "thinking-shimmer",
): void {
  fetch(_DEBUG_INGEST, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Debug-Session-Id": _DEBUG_SESSION,
    },
    body: JSON.stringify({
      sessionId: _DEBUG_SESSION,
      runId,
      hypothesisId,
      location,
      message,
      data,
      timestamp: Date.now(),
    }),
  }).catch(() => {});
}
// #endregion

const MAX_SPREAD_PX = 72;

export function computeShimmerSpread(
  text: string,
  spread: number,
  maxSpread = MAX_SPREAD_PX
): number {
  return Math.min((text?.length ?? 0) * spread, maxSpread);
}

export interface TextShimmerProps {
  children: string;
  as?: ElementType;
  className?: string;
  duration?: number;
  spread?: number;
  debugId?: string;
}

const ShimmerComponent = ({
  children,
  as: Component = "p",
  className,
  duration = 2,
  spread = 2,
  debugId,
}: TextShimmerProps) => {
  const nodeRef = useRef<HTMLElement | null>(null);
  const animationRef = useRef<Animation | null>(null);

  const dynamicSpread = useMemo(
    () => computeShimmerSpread(children ?? "", spread),
    [children, spread]
  );
  const mountIdRef = useRef(
    `${debugId ?? "shimmer"}-${Math.random().toString(36).slice(2, 8)}`
  );
  const prevRef = useRef<{
    children: string;
    dynamicSpread: number;
  } | null>(null);

  useEffect(() => {
    if (!debugId) return;
    _shimmerDebugLog("H4", "shimmer.tsx:mount", "shimmer mounted", {
      debugId,
      mountId: mountIdRef.current,
      children,
      textLength: children.length,
      dynamicSpread,
      duration,
    });
    return () => {
      _shimmerDebugLog("H4", "shimmer.tsx:unmount", "shimmer unmounted", {
        debugId,
        mountId: mountIdRef.current,
      });
    };
  }, [debugId]);

  useEffect(() => {
    if (!debugId) return;
    const prev = prevRef.current;
    if (
      prev &&
      (prev.children !== children || prev.dynamicSpread !== dynamicSpread)
    ) {
      _shimmerDebugLog(
        "H5",
        "shimmer.tsx:props",
        "shimmer text or spread changed",
        {
          debugId,
          mountId: mountIdRef.current,
          children,
          textLength: children.length,
          dynamicSpread,
        }
      );
    }
    prevRef.current = { children, dynamicSpread };
  }, [children, debugId, dynamicSpread]);

  useEffect(() => {
    const node = nodeRef.current;
    if (!node) return;
    animationRef.current?.cancel();
    animationRef.current = node.animate(
      [
        { backgroundPosition: "100% center, 100% center" },
        { backgroundPosition: "0% center, 0% center" },
      ],
      {
        duration: duration * 1000,
        easing: "linear",
        iterations: Infinity,
      }
    );
    if (debugId) {
      _shimmerDebugLog(
        "H6",
        "shimmer.tsx:animation",
        "shimmer animation started",
        {
          debugId,
          mountId: mountIdRef.current,
          children,
          textLength: children.length,
          dynamicSpread,
          duration,
        }
      );
    }
    return () => {
      animationRef.current?.cancel();
      animationRef.current = null;
    };
  }, [debugId, duration]);

  useLayoutEffect(() => {
    if (!debugId) return;
    const node = nodeRef.current;
    if (!node) return;
    const style = window.getComputedStyle(node);
    const lineHeight = Number.parseFloat(style.lineHeight || "0");
    const lineCount =
      lineHeight > 0 ? Math.round(node.getBoundingClientRect().height / lineHeight) : null;
    _shimmerDebugLog("H7", "shimmer.tsx:layout", "shimmer layout snapshot", {
      debugId,
      mountId: mountIdRef.current,
      textLength: children.length,
      dynamicSpread,
      widthPx: Math.round(node.getBoundingClientRect().width),
      heightPx: Math.round(node.getBoundingClientRect().height),
      lineCount,
      backgroundSize: style.backgroundSize,
      backgroundPosition: style.backgroundPosition,
      whiteSpace: style.whiteSpace,
    });
  }, [children, debugId, dynamicSpread]);

  useEffect(() => {
    if (!debugId) return;
    const node = nodeRef.current;
    if (!node) return;
    let frames = 0;
    let raf = 0;
    const start = window.getComputedStyle(node).backgroundPosition;
    const sample = () => {
      frames += 1;
      if (frames < 20) {
        raf = requestAnimationFrame(sample);
        return;
      }
      const end = window.getComputedStyle(node).backgroundPosition;
      _shimmerDebugLog(
        "H8",
        "shimmer.tsx:motion",
        "shimmer background position sample",
        {
          debugId,
          mountId: mountIdRef.current,
          textLength: children.length,
          dynamicSpread,
          startBackgroundPosition: start,
          endBackgroundPosition: end,
        }
      );
    };
    raf = requestAnimationFrame(sample);
    return () => cancelAnimationFrame(raf);
  }, [children, debugId, dynamicSpread]);

  const ComponentTag = Component as ElementType;

  return (
    <ComponentTag
      ref={nodeRef as never}
      className={cn(
        "relative inline-block bg-[length:250%_100%,auto] bg-clip-text text-transparent",
        "[--bg:linear-gradient(90deg,#0000_calc(50%-var(--spread)),var(--color-background),#0000_calc(50%+var(--spread)))] [background-repeat:no-repeat,padding-box]",
        className
      )}
      style={
        {
          "--spread": `${dynamicSpread}px`,
          backgroundImage:
            "var(--bg), linear-gradient(var(--color-muted-foreground), var(--color-muted-foreground))",
          backgroundPosition: "100% center, 100% center",
        } as CSSProperties
      }
    >
      {children}
    </ComponentTag>
  );
};

export const Shimmer = memo(ShimmerComponent);
