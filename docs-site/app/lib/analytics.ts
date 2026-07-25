import type {
  BeforeSend,
  BeforeSendEvent,
} from "@vercel/analytics/react";

function redactAnalyticsUrl(value: string): string {
  const absolute = /^[a-zA-Z][a-zA-Z\d+.-]*:\/\//.test(value);

  try {
    const url = new URL(value, absolute ? undefined : "https://vestry.local");
    url.search = "";
    url.hash = "";
    return absolute ? url.toString() : url.pathname;
  } catch {
    const withoutHash = value.split("#", 1)[0] ?? "";
    return withoutHash.split("?", 1)[0] || "/";
  }
}

export const beforeSendAnalyticsEvent: BeforeSend = (
  event: BeforeSendEvent,
): BeforeSendEvent => ({
  ...event,
  url: redactAnalyticsUrl(event.url),
});
