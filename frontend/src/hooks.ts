import { useCallback } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorText } from './api'

export const apiKey = (path: string) => ['api', path] as const

/**
 * טעינת נתונים מהשרת דרך TanStack Query (מטמון ורענון), עם reload ואפשרות לרענון תקופתי.
 * הממשק נשאר כמו באב הטיפוס: { data, error, loading, reload, setData }. error הוא הטקסט בעברית (message_he).
 */
export function useApi<T = any>(path: string | null, opts: { every?: number } = {}) {
  const qc = useQueryClient()
  const q = useQuery<T>({
    queryKey: apiKey(path ?? ''),
    queryFn: () => api<T>(path as string),
    enabled: !!path,
    refetchInterval: opts.every || false,
  })
  const reload = useCallback(async () => {
    if (path) await q.refetch()
  }, [path, q.refetch]) // eslint-disable-line
  const setData = useCallback((d: T | null) => path && qc.setQueryData(apiKey(path), d), [qc, path])
  return {
    data: (q.data ?? null) as T | null,
    error: q.error ? errorText(q.error) : null,
    loading: q.isFetching,
    reload,
    setData,
  }
}
