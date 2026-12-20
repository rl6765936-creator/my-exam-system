// חלונית העדכונים של התלמידה (S2 #168, עסקי §5.2.3, טכנולוגי §7.2): הלוגיקה בלי רכיבים.
import { T } from '../../texts'

/** התראה כפי ש-GET /me/notifications מחזיר. */
export type UpdateNotice = {
  id: number
  kind: string
  title: string
  body: string | null
  link: string | null
  read: boolean
  created_at: string
}

/** מפתח ב-sessionStorage: החלונית קופצת פעם אחת בכניסה, ו-X לא קורא לשרת ולכן העדכונים נשארים במונה. */
export const UPDATES_SEEN_KEY = 'updates_seen'

/** העדכונים שמוצגים בחלונית: רק מה שלא נקרא, החדשים ראשונים. */
export function unreadUpdates(items: UpdateNotice[]): UpdateNotice[] {
  return items.filter((n) => !n.read).sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id - a.id)
}

/** החלונית קופצת רק כשיש עדכונים שלא נקראו, ורק פעם אחת בכניסה. */
export function shouldShowUpdates(items: UpdateNotice[], seen: boolean): boolean {
  return !seen && unreadUpdates(items).length > 0
}

/** התווית של סוג העדכון. סוג לא מוכר מקבל "עדכון". */
export function kindLabel(kind: string): string {
  return T.student.updates.kinds[kind] ?? T.student.updates.kinds.default
}

/** האם לעדכון יש קישור שמוביל לאירוע (בעדכון על אירוע שבוטל הקישור הוא לדף הבית בלבד). */
export const hasEventLink = (n: UpdateNotice): boolean => !!n.link && n.link.includes('event=')
