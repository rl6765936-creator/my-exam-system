// התפריט של אזור התלמידה (#13). כל מסך כאן חייב להופיע ב-ROUTE_ROLES (access.tsx) כמסך של תלמידה בלבד.
import { useApi } from './hooks'
import { T } from './texts'

export const STUDENT_NAV: { to: string; label: string }[] = [
  { to: '/me', label: T.nav.student.home },
  { to: '/me/makeups', label: T.nav.student.makeups },
  { to: '/me/requests', label: T.nav.student.requests },
  { to: '/me/results', label: T.nav.student.results },
]

/** כרטיס חובה מ-GET /me/duties: רק השדה שקובע אם התלמידה צריכה לפעול (השרת: services/makeup_requests.duty_card). */
type DutyLite = { next_action: 'request' | 'pending' | 'pick' | 'assigned' | null }

/** כמה השלמות מחכות לפעולה של התלמידה (להגיש בקשה או לבחור יום). אותו מפתח שאילתה כמו מסך ההשלמות, כך שהמונה מתעדכן אחרי כל פעולה שם. */
export function useMakeupsWaiting(enabled: boolean): { count: number; reload: () => Promise<void> } {
  const duties = useApi<{ cards: DutyLite[] }>(enabled ? '/me/duties' : null, { every: 120000 })
  const count = (duties.data?.cards ?? []).filter((c) => c.next_action === 'request' || c.next_action === 'pick').length
  return { count, reload: duties.reload }
}
