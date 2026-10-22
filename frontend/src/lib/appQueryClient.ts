import { QueryClient } from '@tanstack/react-query'

// React Query observers retain the client they were constructed with. Replacing
// the provider's client during Fast Refresh splits observers from mutations/WS.
export const appQueryClient: QueryClient =
  import.meta.hot?.data?.appQueryClient ?? new QueryClient()

appQueryClient.setDefaultOptions({
  queries: {
    staleTime: 1000 * 60 * 5,
    retry: 1,
    refetchOnWindowFocus: false,
  },
})

if (import.meta.hot?.data) {
  import.meta.hot.data.appQueryClient = appQueryClient
}
