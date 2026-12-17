// התפריט של אזור התלמידה (#13). כל מסך כאן חייב להופיע ב-ROUTE_ROLES (access.tsx) כמסך של תלמידה בלבד.
import { T } from './texts'

export const STUDENT_NAV: { to: string; label: string }[] = [
  { to: '/me', label: T.nav.student.home },
  { to: '/me/makeups', label: T.nav.student.makeups },
  { to: '/me/missing', label: T.nav.student.missing },
  { to: '/me/requests', label: T.nav.student.requests },
  { to: '/me/results', label: T.nav.student.results },
]
