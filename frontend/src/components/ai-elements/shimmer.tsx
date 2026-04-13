"use client";

import { cn } from "@/lib/utils";
import type { CSSProperties, ElementType } from "react";
import { memo, useEffect, useMemo, useRef } from "react";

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
}

const ShimmerComponent = ({
  children,
  as: Component = "p",
  className,
  duration = 2,
  spread = 2,
}: TextShimmerProps) => {
  const nodeRef = useRef<HTMLElement | null>(null);
  const animationRef = useRef<Animation | null>(null);

  const dynamicSpread = useMemo(
    () => computeShimmerSpread(children ?? "", spread),
    [children, spread]
  );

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
    return () => {
      animationRef.current?.cancel();
      animationRef.current = null;
    };
  }, [duration, dynamicSpread]);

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
