"use client";

import {
  Copy01Icon,
  FileCodeIcon,
  Tick02Icon,
} from "@hugeicons/core-free-icons";
import { HugeiconsIcon } from "@hugeicons/react";
import { useEffect, useRef, useState } from "react";

type CopyState = "idle" | "copying" | "copied" | "error";

const markdownCache = new Map<string, Promise<string>>();

function withBasePath(href: string) {
  if (/^\w+:/.test(href) || href.startsWith("//")) return href;

  const baseUrl =
    typeof import.meta.env.BASE_URL === "string"
      ? import.meta.env.BASE_URL.replace(/\/$/, "")
      : "";

  return `${baseUrl}${href}`;
}

async function loadMarkdown(markdownUrl: string) {
  const cached = markdownCache.get(markdownUrl);
  if (cached) return cached;

  const request = fetch(withBasePath(markdownUrl)).then(async (response) => {
    if (!response.ok) {
      throw new Error(`Unable to load Markdown (${response.status})`);
    }

    return response.text();
  });

  markdownCache.set(markdownUrl, request);

  try {
    return await request;
  } catch (error) {
    markdownCache.delete(markdownUrl);
    throw error;
  }
}

export function DocsPageActions({ markdownUrl }: { markdownUrl: string }) {
  const [copyState, setCopyState] = useState<CopyState>("idle");
  const resetTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (resetTimer.current) clearTimeout(resetTimer.current);
    },
    [],
  );

  async function copyForLlm() {
    if (copyState === "copying") return;

    setCopyState("copying");

    try {
      const markdown = await loadMarkdown(markdownUrl);
      await navigator.clipboard.writeText(markdown);
      setCopyState("copied");
    } catch {
      setCopyState("error");
    }

    if (resetTimer.current) clearTimeout(resetTimer.current);
    resetTimer.current = setTimeout(() => setCopyState("idle"), 2000);
  }

  const copyStatus =
    copyState === "copied"
      ? "Copied to clipboard"
      : copyState === "error"
        ? "Copy failed"
        : "";

  return (
    <nav className="vestry-page-actions" aria-label="Page actions">
      <button
        type="button"
        className="vestry-page-action"
        disabled={copyState === "copying"}
        onClick={copyForLlm}
      >
        <span
          className="vestry-copy-icon"
          data-copied={copyState === "copied" ? "true" : "false"}
          aria-hidden
        >
          <span className="vestry-copy-icon-state vestry-copy-icon-idle">
            <HugeiconsIcon icon={Copy01Icon} size={17} strokeWidth={1.7} />
          </span>
          <span className="vestry-copy-icon-state vestry-copy-icon-success">
            <HugeiconsIcon icon={Tick02Icon} size={17} strokeWidth={1.9} />
          </span>
        </span>
        <span>Copy for LLM</span>
        <span className="sr-only" aria-live="polite">
          {copyStatus}
        </span>
      </button>
      <span className="vestry-page-actions-divider" aria-hidden />
      <a
        className="vestry-page-action"
        href={withBasePath(markdownUrl)}
        target="_blank"
        rel="noreferrer"
      >
        <HugeiconsIcon
          icon={FileCodeIcon}
          size={17}
          strokeWidth={1.7}
          aria-hidden
        />
        <span>View as Markdown</span>
      </a>
    </nav>
  );
}
