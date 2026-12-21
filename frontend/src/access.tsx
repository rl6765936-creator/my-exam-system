// ניתוב לפי תפקיד: כל מסך פתוח רק לתפקידים שלו, וכל תפקיד נוחת באזור שלו.
// זו רק שכבת נוחות. ההרשאות עצמן נאכפות בשרת (security.py), ואותה חלוקה נבדקת שם
// ב-backend/tests/test_route_roles.py (שקוראת את הטבלה הזו) וב-test_api_shell.py.
import { useEffect, type ReactNode } from 'react'
import { matchPath, Navigate } from 'react-router-dom'
import { hasRole, useAuth, type Me, type Role } from './auth'
import { T } from './texts'
import { useToast } from './ui'

const STAFF: Role[] = ['coordinator', 'secretary', 'super_role']
const WORKERS: Role[] = ['coordinator', 'secretary']
const STUDENT: Role[] = ['student']
const COORDINATOR: Role[] = ['coordinator']
const SECRETARY: Role[] = ['secretary']
const ADMIN: Role[] = ['super_role']
const CLASSES_ADMIN: Role[] = ['secretary', 'super_role'] // U11 (#452): מי שמנהלת תלמידות, וניהול המערכת

/** כל המסכים והתפקידים שמורשות להיכנס אליהם. מסך שלא מופיע כאן חסום לכולן. */
export const ROUTE_ROLES: Record<string, Role[]> = {
  // תלמידה
  '/me': STUDENT,
  '/me/makeups': STUDENT,
  '/me/requests': STUDENT,
  '/me/results': STUDENT,
  // צוות (צפייה)
  '/board': STAFF,
  '/events/:id': STAFF,
  '/slots/:id': STAFF,
  '/makeup-sessions': STAFF, // מועדי השלמה (M2): צפייה והערות לכל הצוות, יצירה ושינוי רק למזכירות
  '/debts': STAFF,
  '/reports/old-debts': STAFF,
  '/quiz-records': STAFF, // בחנים וצפייה (052): צפייה לכל הצוות, ייבוא למרכזות ולמזכירות
  '/settings': STAFF,
  '/demo': STAFF,
  // יצירה ועריכה של אירועים
  '/events/new': WORKERS,
  '/events/:id/edit': WORKERS,
  // מרכזת
  '/home': COORDINATOR,
  '/coordinator/events': COORDINATOR,
  '/coordinator/debts': COORDINATOR,
  '/coordinator/calls': COORDINATOR,
  '/coordinator/eligibility': COORDINATOR, // M3, M4: אישור בקשות השלמה (יום וסיבה)
  '/coordinator/makeup-lookup': COORDINATOR, // M4: "חובה להגיע אליה" – בקשות של תלמידה לפי ת"ז
  '/coordinator/settings': COORDINATOR, // U2: ההגדרות שלי – כל מרכזת רק את שלה
  '/postpone': WORKERS, // הרשימה בשרת פתוחה גם למזכירות; ההחלטה עצמה רק למרכזת
  // מזכירות
  '/secretary/today': SECRETARY,
  '/secretary/queue': SECRETARY,
  '/secretary/imports': SECRETARY,
  '/secretary/graduates': SECRETARY,
  '/secretary/calls': SECRETARY,
  '/secretary/calendar': SECRETARY,
  '/secretary/students': SECRETARY,
  '/secretary/student-passwords': SECRETARY, // U13 (#454): סיסמאות זמניות לכיתות ופתקים להדפסה
  '/secretary/on-behalf': SECRETARY, // R2 (#241): אישור בשם מרכזת, רק מה שהמרכזת התירה
  // ניהול המערכת
  '/admin': ADMIN,
  '/admin/settings': ADMIN,
  '/admin/staff-import': ADMIN, // U14 (#455): ייבוא צוות מאקסל
  '/super/requests': ADMIN, // R1 (#201): אישור במקום מרכזת
  // E8 (#157): התנגשויות מהלוח המיובא (F12). מזכירות – הכול; מרכזת – שלה
  '/import-clashes': WORKERS,
  // בקשות אישור על התנגשות (E4)
  '/approvals': WORKERS,
  '/approvals/:id': STAFF, // תפקיד-על: צפייה; האישור ב-/super/requests
  // הודעה לכל הכיתה (U10, #449): מרכזת לקבוצות שבתחום שלה, מזכירה ותפקיד-על לכל קבוצה
  '/messages': STAFF,
  '/messages/:id': STAFF,
  // U11 (#452): ניהול כיתות אם
  '/home-classes': CLASSES_ADMIN,
}

/** מסכים שנפתחים בלי התחברות (משימה 107). הם לא בטבלה, כי אין בהם מידע של אף משתמשת. */
export const PUBLIC_ROUTES = ['/forgot-password', '/reset-password']

/** התבנית שמתאימה לכתובת (למשל /events/12 ← /events/:id), או undefined. */
export function routePattern(pathname: string): string | undefined {
  const path = pathname.split(/[?#]/)[0]
  // קודם התאמה מדויקת, כדי ש-/events/new לא ייתפס כ-/events/:id
  if (ROUTE_ROLES[path]) return path
  return Object.keys(ROUTE_ROLES).find((p) => matchPath({ path: p, end: true }, path))
}

/** האם המשתמשת רשאית להיכנס לכתובת. */
export function canAccess(me: Pick<Me, 'roles'> | null, pathname: string): boolean {
  const p = routePattern(pathname)
  return !!p && hasRole(me, ...ROUTE_ROLES[p])
}

/** מסך הבית של כל תפקיד. */
export function landingPath(me: Pick<Me, 'roles' | 'settings'> | null): string {
  if (!me) return '/'
  if (hasRole(me, 'student')) return '/me'
  if (hasRole(me, 'coordinator')) return me.settings?.landing === 'board' ? '/board' : '/home'
  if (hasRole(me, 'secretary')) return '/secretary/today'
  if (hasRole(me, 'super_role')) return '/super/requests'
  return '/'
}

/** נכנסת לכתובת שאינה שלה: הודעה, ומעבר למסך הבית שלה. */
function Forbidden() {
  const toast = useToast()
  useEffect(() => {
    toast(T.access.forbidden, true)
  }, []) // eslint-disable-line
  return <Navigate to="/" replace />
}

/** שומר על מסך: מציג אותו רק לתפקידים שמורשות לפי ROUTE_ROLES[pattern]. */
export function RequireRole({ pattern, children }: { pattern: string; children: ReactNode }) {
  const { me } = useAuth()
  const roles = ROUTE_ROLES[pattern]
  if (!roles || !hasRole(me, ...roles)) return <Forbidden />
  return <>{children}</>
}

/** מפנה כל תפקיד לאזור שלו. משתמשת בלי תפקיד מוכר נשארת עם הודעה. */
export function Landing() {
  const { me } = useAuth()
  if (!me) return null
  const to = landingPath(me)
  if (to === '/') return <div className="note bad">{T.access.noArea}</div>
  return <Navigate to={to} replace />
}
