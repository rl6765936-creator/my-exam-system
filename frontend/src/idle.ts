// ניתוק אחרי חוסר פעילות (אפיון טכנולוגי §3.3, החלטה 92): תלמידות נכנסות ממחשבים משותפים.
// משך הזמן מגיע מהשרת (idle_logout_minutes ב-/me, ההגדרה auth.student_idle_logout_minutes בטבלת settings).
import { useEffect } from 'react'

const ACTIVITY = ['mousedown', 'mousemove', 'keydown', 'wheel', 'touchstart'] as const

/** קורא ל-onIdle אחרי `minutes` דקות בלי עכבר או מקלדת. null או 0 = בלי ניתוק. */
export function useIdleLogout(minutes: number | null | undefined, onIdle: () => void) {
  useEffect(() => {
    if (!minutes || minutes <= 0) return
    let timer: ReturnType<typeof setTimeout>
    const reset = () => {
      clearTimeout(timer)
      timer = setTimeout(onIdle, minutes * 60_000)
    }
    ACTIVITY.forEach((e) => window.addEventListener(e, reset, { passive: true }))
    reset()
    return () => {
      clearTimeout(timer)
      ACTIVITY.forEach((e) => window.removeEventListener(e, reset))
    }
  }, [minutes, onIdle])
}
