import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'

/** טעינת נתונים מהשרת, עם reload ואפשרות לרענון תקופתי. */
export function useApi<T = any>(path: string | null, opts: { every?: number } = {}) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(!!path)
  const seq = useRef(0)

  const reload = useCallback(async () => {
    if (!path) return
    const my = ++seq.current
    setLoading(true)
    try {
      const d = await api<T>(path)
      if (my === seq.current) {
        setData(d)
        setError(null)
      }
    } catch (e: any) {
      if (my === seq.current) setError(e.message)
    } finally {
      if (my === seq.current) setLoading(false)
    }
  }, [path])

  useEffect(() => {
    reload()
    if (!opts.every) return
    const t = setInterval(reload, opts.every)
    return () => clearInterval(t)
  }, [reload, opts.every])

  return { data, error, loading, reload, setData }
}
