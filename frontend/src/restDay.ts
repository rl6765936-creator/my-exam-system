import { useSyncExternalStore } from 'react'

/** שבת וחג (החלטה 900): השרת מחזיר 503 עם הקוד rest_day, וכל האתר מציג מסך "המערכת סגורה". */
let message: string | null = null
const listeners = new Set<() => void>()

export function setRestDay(text: string | null) {
  if (text === message) return
  message = text
  listeners.forEach((l) => l())
}

export function useRestDay(): string | null {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l)
      return () => listeners.delete(l)
    },
    () => message,
  )
}
