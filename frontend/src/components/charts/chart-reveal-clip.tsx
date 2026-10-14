"use client";

import type { Transition } from "motion/react";
import { animate, motion, useMotionValue, useReducedMotion, useTransform } from "motion/react";
import { useLayoutEffect, useRef } from "react";
import { clipRevealTransition } from "./animation";

export type ChartRevealClipMode = "reveal" | "conceal";

export interface ChartRevealClipProps {
  clipPathId: string;
  height: number;
  targetWidth: number;
  enterTransition?: Transition;
  /** Bumps when motion settings change to replay the reveal. */
  revealEpoch: number;
  /** Extra inset around the clip rect so edge glyphs are not cut off. */
  padding?: number;
  /** When false, clip stays at full width (no grow animation). */
  animating?: boolean;
  /** Reveal grows 0 → full; conceal shrinks full → 0 (ready → loading). */
  mode?: ChartRevealClipMode;
  /** Called when the current reveal or conceal animation finishes. */
  onComplete?: () => void;
}

/**
 * Left-to-right clip reveal for cartesian series.
 * Grows clip rect width from 0 → full (true LTR; scaleX is avoided — it reveals from center).
 */
export function ChartRevealClip({
  clipPathId,
  height,
  targetWidth,
  enterTransition,
  revealEpoch,
  padding = 0,
  animating = true,
  mode = "reveal",
  onComplete,
}: ChartRevealClipProps) {
  const paddedWidth = Math.max(0, targetWidth + padding * 2);
  const paddedHeight = height + padding * 2;
  const progress = useMotionValue(animating && mode === "reveal" ? 0 : 1);
  const width = useTransform(() => progress.get() * paddedWidth);
  const x = useTransform(() => -padding + (mode === "conceal" ? (1 - progress.get()) * paddedWidth : 0));
  const reducedMotion = useReducedMotion();
  const rectRef = useRef<SVGRectElement>(null);
  const optionsRef = useRef({ enterTransition, onComplete, paddedWidth, padding });
  optionsRef.current = { enterTransition, onComplete, paddedWidth, padding };

  // Geometry changes only change the transforms above; a replay is owned by
  // the epoch, never by a resize or React render. Stop superseded animations.
  // biome-ignore lint/correctness/useExhaustiveDependencies: replay identity is an explicit animation input
  useLayoutEffect(() => {
    const start = !animating || mode === "conceal" ? 1 : 0;
    progress.jump(start);
    // Motion batches SVG writes to its next frame. The reset must already be
    // reflected in the DOM before this commit can paint the new series.
    rectRef.current?.setAttribute("width", String(start * optionsRef.current.paddedWidth));
    rectRef.current?.setAttribute("x", String(-optionsRef.current.padding));
    if (!animating) return;
    const controls = animate(progress, mode === "conceal" ? 0 : 1, {
      ...clipRevealTransition(optionsRef.current.enterTransition),
      ...(reducedMotion ? { duration: 0 } : {}),
      onComplete: () => optionsRef.current.onComplete?.(),
    });
    return () => controls.stop();
  }, [animating, mode, progress, reducedMotion, revealEpoch]);

  return (
    <clipPath id={clipPathId}>
      <motion.rect ref={rectRef} height={paddedHeight} width={width} x={x} y={-padding} />
    </clipPath>
  );
}
