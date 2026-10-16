import {
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { readBrowserState, writeBrowserState } from "@/lib/browser-state";

const DEFAULT_SIDEBAR_WIDTH = 248;
const MIN_SIDEBAR_WIDTH = 216;
const MAX_SIDEBAR_WIDTH = 360;
const MIN_CONTENT_WIDTH = 480;
const KEYBOARD_STEP = 8;
const STORAGE_KEY = "vestry-docs-sidebar-width";

function clampSidebarWidth(value: number) {
  const viewportMaximum =
    typeof window === "undefined"
      ? MAX_SIDEBAR_WIDTH
      : window.innerWidth - MIN_CONTENT_WIDTH;
  const maximum = Math.max(
    MIN_SIDEBAR_WIDTH,
    Math.min(MAX_SIDEBAR_WIDTH, viewportMaximum),
  );

  return Math.min(maximum, Math.max(MIN_SIDEBAR_WIDTH, Math.round(value)));
}

function applySidebarWidth(value: number) {
  document.documentElement.style.setProperty(
    "--vestry-docs-sidebar-width",
    `${value}px`,
  );
}

export function DocsSidebarResizer() {
  const [width, setWidth] = useState(DEFAULT_SIDEBAR_WIDTH);
  const [dragging, setDragging] = useState(false);
  const widthRef = useRef(DEFAULT_SIDEBAR_WIDTH);
  const draggingRef = useRef(false);
  const dragStartRef = useRef({ pointerX: 0, width: DEFAULT_SIDEBAR_WIDTH });
  const bodyStyleRef = useRef({ cursor: "", userSelect: "" });

  const updateWidth = useCallback((nextWidth: number, persist = false) => {
    const clampedWidth = clampSidebarWidth(nextWidth);
    widthRef.current = clampedWidth;
    setWidth(clampedWidth);
    applySidebarWidth(clampedWidth);

    if (persist) {
      writeBrowserState(STORAGE_KEY, String(clampedWidth));
    }
  }, []);

  const restoreBodyInteraction = useCallback(() => {
    document.body.style.cursor = bodyStyleRef.current.cursor;
    document.body.style.userSelect = bodyStyleRef.current.userSelect;
  }, []);

  useEffect(() => {
    const storedWidth = Number.parseInt(
      readBrowserState(STORAGE_KEY) ?? "",
      10,
    );
    updateWidth(
      Number.isFinite(storedWidth) ? storedWidth : DEFAULT_SIDEBAR_WIDTH,
    );

    const handleResize = () => updateWidth(widthRef.current);
    window.addEventListener("resize", handleResize);

    return () => {
      window.removeEventListener("resize", handleResize);
      if (draggingRef.current) restoreBodyInteraction();
    };
  }, [restoreBodyInteraction, updateWidth]);

  const handlePointerDown = (event: ReactPointerEvent<HTMLHRElement>) => {
    if (event.button !== 0) return;

    dragStartRef.current = {
      pointerX: event.clientX,
      width: widthRef.current,
    };
    bodyStyleRef.current = {
      cursor: document.body.style.cursor,
      userSelect: document.body.style.userSelect,
    };
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    event.currentTarget.setPointerCapture(event.pointerId);
    draggingRef.current = true;
    setDragging(true);
  };

  const handlePointerMove = (event: ReactPointerEvent<HTMLHRElement>) => {
    if (!draggingRef.current) return;

    updateWidth(
      dragStartRef.current.width +
        event.clientX -
        dragStartRef.current.pointerX,
    );
  };

  const finishDrag = (event: ReactPointerEvent<HTMLHRElement>) => {
    if (!draggingRef.current) return;

    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    draggingRef.current = false;
    setDragging(false);
    restoreBodyInteraction();
    writeBrowserState(STORAGE_KEY, String(widthRef.current));
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLHRElement>) => {
    let nextWidth: number | null = null;

    if (event.key === "ArrowLeft") {
      nextWidth = widthRef.current - (event.shiftKey ? 24 : KEYBOARD_STEP);
    } else if (event.key === "ArrowRight") {
      nextWidth = widthRef.current + (event.shiftKey ? 24 : KEYBOARD_STEP);
    } else if (event.key === "Home") {
      nextWidth = MIN_SIDEBAR_WIDTH;
    } else if (event.key === "End") {
      nextWidth = MAX_SIDEBAR_WIDTH;
    }

    if (nextWidth === null) return;

    event.preventDefault();
    updateWidth(nextWidth, true);
  };

  const resetWidth = () => updateWidth(DEFAULT_SIDEBAR_WIDTH, true);

  return (
    <hr
      className="vestry-sidebar-resizer"
      data-dragging={dragging}
      aria-label="Resize documentation sidebar"
      aria-orientation="vertical"
      aria-valuemin={MIN_SIDEBAR_WIDTH}
      aria-valuemax={MAX_SIDEBAR_WIDTH}
      aria-valuenow={width}
      tabIndex={0}
      onDoubleClick={resetWidth}
      onKeyDown={handleKeyDown}
      onPointerCancel={finishDrag}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={finishDrag}
    />
  );
}
