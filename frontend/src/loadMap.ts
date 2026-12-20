// לוח עומס צבוע (Issue #150, E3; עסקי §5.1.1 סעיף 3, טכנולוגי §5.2). עזרים טהורים לרכיב LoadCalendar.
import { T } from './texts'

export type LoadDay = {
  date: string; school_day: boolean; holiday: string | null; score: number; level: number; events: number
  expected: 'clash' | 'load' | null
}
export type LoadMap = { month: string; students: number; days: LoadDay[] }

/** מי המשתתפות: קבוצה מהטופס (עם הוצאות והוספות), או אירוע קיים (שינוי תאריך). */
export type LoadQuery = {
  group?: string // "<group_type>:<group_id>" כמו בטופס
  exclude?: number[]
  add?: number[]
  eventId?: number
  excludeEventId?: number // עריכה: לפי המשתתפות שבטופס, בלי האירוע הנערך עצמו (FIX67)
  type?: string
  blockedBefore?: number | ''
  blockedAfter?: number | ''
  time?: string // U3: שעה ומשך – שני מבחנים באותו יום בשעות שלא חופפות הם עומס, לא התנגשות
  durationMinutes?: number | null
}

/** בלי קבוצה ובלי אירוע אין למי לחשב עומס. */
export const hasParticipants = (q: LoadQuery) => !!q.eventId || !!q.group

/** הכתובת של GET /conflicts/load-map לחודש (YYYY-MM). */
export function loadMapUrl(month: string, q: LoadQuery): string {
  const p = new URLSearchParams({ month })
  if (q.eventId) p.set('event_id', String(q.eventId))
  else if (q.group) {
    const [gt, gid] = q.group.split(':')
    p.set('group_type', gt)
    if (gid) p.set('group_id', gid)
    for (const id of q.exclude || []) p.append('exclude_ids', String(id))
    for (const id of q.add || []) p.append('add_ids', String(id))
    if (q.excludeEventId) p.set('exclude_event_id', String(q.excludeEventId))
  }
  if (q.type) {
    p.set('type', q.type)
    if (q.blockedBefore !== undefined && q.blockedBefore !== '') p.set('blocked_before', String(q.blockedBefore))
    if (q.blockedAfter !== undefined && q.blockedAfter !== '') p.set('blocked_after', String(q.blockedAfter))
    if (q.time && q.durationMinutes) {
      p.set('time', q.time)
      p.set('duration_minutes', String(q.durationMinutes))
    }
  }
  return `/conflicts/load-map?${p.toString()}`
}

/** "2026-12-18" → "2026-12". */
export const monthOf = (isoDate: string) => isoDate.slice(0, 7)

/** החודש הבא / הקודם. */
export function shiftMonth(month: string, n: number): string {
  const [y, m] = month.split('-').map(Number)
  const d = new Date(Date.UTC(y, m - 1 + n, 1))
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`
}

/** כמה תאים ריקים לפני היום הראשון (השבוע מתחיל ביום ראשון). */
export function leadingBlanks(month: string): number {
  const [y, m] = month.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, 1)).getUTCDay()
}

/** מחלקות ה-CSS של תא: רמת העומס, יום שאינו יום לימודים, התנגשות צפויה, ונבחר. */
export function dayClass(d: LoadDay, selected: string): string {
  const c = [d.school_day ? `l${d.level}` : 'off']
  if (d.school_day && d.expected) c.push(`x-${d.expected}`)
  if (d.date === selected) c.push('sel')
  return c.join(' ')
}

/** הכיתוב בריחוף ולקוראי מסך. */
export function dayTitle(d: LoadDay): string {
  if (!d.school_day) return d.holiday ? `${d.holiday} – ${T.load.notSchoolDay}` : T.load.notSchoolDay
  const parts = [`${T.load.levels[d.level]}`, T.load.events(d.events)]
  if (d.expected === 'clash') parts.push(T.load.expectedClash)
  else if (d.expected === 'load') parts.push(T.load.expectedLoad)
  return parts.join(' · ')
}
