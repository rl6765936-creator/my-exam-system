import { QueryClient } from '@tanstack/react-query'
import { ApiError } from './api'

/** מטמון הנתונים של הלקוח (TanStack Query). שגיאת 4xx לא מנסה שוב: התשובה לא תשתנה. */
export function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: (count, err) => !(err instanceof ApiError && err.status >= 400 && err.status < 500) && count < 2,
        refetchOnWindowFocus: false,
      },
    },
  })
}
