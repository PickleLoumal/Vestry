"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  type ChartPhase,
  type ChartStatus,
  resolveRestingChartPhase,
} from "./chart-phase";

export interface UseChartPhaseOrchestratorOptions {
  chartStatus: ChartStatus;
  targetData: Record<string, unknown>[];
  skeletonData: Record<string, unknown>[];
  animationDuration: number;
  yDomainTweenDuration: number;
  /** Signature of motion URL state — replays clip reveal in Studio. */
  revealSignature?: string;
  /** Skip mount/signature enter reveal (static docs previews). */
  skipEnterReveal?: boolean;
}

export function useChartPhaseOrchestrator({
  chartStatus,
  targetData,
  skeletonData,
  animationDuration,
  yDomainTweenDuration,
  revealSignature = "",
  skipEnterReveal = false,
}: UseChartPhaseOrchestratorOptions) {
  const [chartPhase, setChartPhase] = useState<ChartPhase>(() =>
    resolveRestingChartPhase(chartStatus)
  );
  // Data is derived in the same render as the caller's x-domain. Mirroring
  // targetData through an effect briefly filters the old series by the new
  // range, producing an empty frame followed by a second domain update.
  const plotData = chartPhase === "loading" || chartPhase === "exiting"
    ? skeletonData
    : targetData;
  const [revealEpoch, setRevealEpoch] = useState(0);
  const [concealEpoch, setConcealEpoch] = useState(0);
  const [isLoaded, setIsLoaded] = useState(() => chartStatus === "ready");
  const prevStatusRef = useRef(chartStatus);
  const phaseRef = useRef(chartPhase);
  phaseRef.current = chartPhase;

  // Phase and replay identity must be committed together. Advancing identity
  // in a later effect mounts the clip once, then immediately replaces it.
  const beginReveal = useCallback(() => {
    setRevealEpoch((epoch) => epoch + 1);
    setChartPhase("revealing");
    setIsLoaded(false);
  }, []);

  // biome-ignore lint/complexity/noExcessiveCognitiveComplexity: status transition branches for animation durations
  useEffect(() => {
    const prevStatus = prevStatusRef.current;
    if (prevStatus === chartStatus) {
      return;
    }
    prevStatusRef.current = chartStatus;

    if (chartStatus === "ready" && prevStatus === "loading") {
      setIsLoaded(false);
      if (animationDuration <= 0) {
        if (yDomainTweenDuration <= 0) {
          beginReveal();
        } else {
          setChartPhase("gridTweenReady");
        }
      } else {
        setChartPhase("exiting");
      }
      return;
    }

    if (chartStatus === "loading" && prevStatus === "ready") {
      setIsLoaded(false);
      if (animationDuration <= 0) {
        if (yDomainTweenDuration <= 0) {
          setChartPhase("loading");
        } else {
          setChartPhase("gridTweenLoading");
        }
      } else {
        setConcealEpoch((epoch) => epoch + 1);
        setChartPhase("exitingReady");
      }
    }
  }, [
    beginReveal,
    animationDuration,
    chartStatus,
    yDomainTweenDuration,
  ]);

  const [revealRequest, setRevealRequest] = useState<{
    signature: string; duration: number; skip: boolean;
  } | null>(null);
  // Adjust this component's state before React commits its children. An effect
  // would commit the new data with a fully open old clip, then reset it later.
  if (
    revealRequest?.signature !== revealSignature ||
    revealRequest?.duration !== animationDuration ||
    revealRequest?.skip !== skipEnterReveal
  ) {
    setRevealRequest({ signature: revealSignature, duration: animationDuration, skip: skipEnterReveal });
    if (!skipEnterReveal && chartStatus === "ready" &&
      (chartPhase === "ready" || chartPhase === "revealing")) {
      beginReveal();
    }
  }

  /** Loading pulse exit finished — tween grid to ready spacing next. */
  const notifyLoadingPulseComplete = useCallback(() => {
    if (phaseRef.current !== "exiting") {
      return;
    }
    setChartPhase("gridTweenReady");
  }, []);

  /** Ready series conceal finished — tween grid to loading spacing next. */
  const notifyRevealConcealComplete = useCallback(() => {
    if (phaseRef.current !== "exitingReady") {
      return;
    }
    setChartPhase("gridTweenLoading");
  }, []);

  /** Grid tween finished — enter the next resting phase. */
  const notifyYDomainTweenComplete = useCallback(() => {
    if (phaseRef.current === "gridTweenLoading") {
      setChartPhase("loading");
      return;
    }
    if (phaseRef.current === "gridTweenReady") {
      beginReveal();
    }
  }, [beginReveal]);

  const notifyRevealComplete = useCallback(() => {
    if (phaseRef.current !== "revealing") return;
    setChartPhase("ready");
    setIsLoaded(true);
  }, []);

  useEffect(() => {
    if (chartPhase === "revealing" && animationDuration <= 0) {
      notifyRevealComplete();
    }
  }, [animationDuration, chartPhase, notifyRevealComplete]);

  return {
    chartPhase,
    plotData,
    revealEpoch,
    concealEpoch,
    isLoaded,
    notifyLoadingPulseComplete,
    notifyRevealConcealComplete,
    notifyRevealComplete,
    notifyYDomainTweenComplete,
  };
}
