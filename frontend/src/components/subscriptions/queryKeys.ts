export const subscriptionKeys = {
  all: ['subscriptions'] as const,
  list: (activeOnly: boolean, asOf: string) =>
    [...subscriptionKeys.all, 'list', activeOnly, asOf] as const,
  occurrences: (start: string, end: string, asOf: string) =>
    [...subscriptionKeys.all, 'occurrences', start, end, asOf] as const,
  appStoreLookup: (sourceUrl?: string | null) =>
    [...subscriptionKeys.all, 'app-store-lookup', sourceUrl] as const,
}
