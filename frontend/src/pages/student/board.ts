// הלוח של התלמידה (S1 #149): לוגיקה בלי תצוגה – לשוניות, טווח התצוגה, דפדוף בתוך שנת הלימודים ופס 7 הימים.
import type { components } from '../../generated/api-schema'
import { addDays, iso, monthStart, parse, weekStart } from '../../dates'
import { typeIcon } from '../../ui'

export type BoardItem = components['schemas']['BoardItemOut']
export type BoardTab = components['schemas']['BoardTabOut']
export type BoardData = components['schemas']['BoardOut']
export type View = 'week' | 'month'
export type Year = { start: string; end: string }

/** פריט בלי לשונית (חג, מועד השלמה כללי, אירוע של כל המוסד) מופיע בכל הלשוניות (החלטה 241). */
export const inTab = (it: BoardItem, tab: string) => tab === 'all' || !it.tab || it.tab === tab

export const byTime = (a: BoardItem, b: BoardItem) => (a.time || '').localeCompare(b.time || '')
export const onDay = (items: BoardItem[], d: string) => items.filter((i) => i.date === d).sort(byTime)

/** הסמל של כל סוג פריט (עסקי §5.2.2). */
export const itemIcon = (it: BoardItem) =>
  it.kind === 'holiday' ? 'holiday' : it.kind.startsWith('makeup') ? 'makeup' : typeIcon(it.type)

/** 7 הימים הקרובים, מהיום, גם כשהם עוברים לשבוע הבא. כל המסגרות – בלי סינון לפי לשונית. */
export const nextSevenDays = (today: string) => Array.from({ length: 7 }, (_, i) => addDays(today, i))

const monthEnd = (s: string) => {
  const d = parse(monthStart(s))
  d.setMonth(d.getMonth() + 1, 0)
  return iso(d)
}

/** הימים שמוצגים: שבוע מיום ראשון, או 6 שורות של חודש (מיום ראשון שלפני ה-1 בחודש). */
export function viewDays(view: View, anchor: string): string[] {
  const start = view === 'week' ? weekStart(anchor) : weekStart(monthStart(anchor))
  return Array.from({ length: view === 'week' ? 7 : 42 }, (_, i) => addDays(start, i))
}

/** הטווח שהתצוגה מכסה בפועל (בחודש: מה-1 עד סוף החודש). */
export function viewRange(view: View, anchor: string): [string, string] {
  if (view === 'week') return [weekStart(anchor), addDays(weekStart(anchor), 6)]
  return [monthStart(anchor), monthEnd(anchor)]
}

export const clampToYear = (d: string, y: Year) => (d < y.start ? y.start : d > y.end ? y.end : d)

/** דפדוף לאורך שנת הלימודים הנוכחית בלבד (עסקי §5.2.1). */
export const canPrev = (view: View, anchor: string, y: Year) => viewRange(view, anchor)[0] > y.start
export const canNext = (view: View, anchor: string, y: Year) => viewRange(view, anchor)[1] < y.end

export function move(view: View, anchor: string, n: number, y: Year): string {
  if (view === 'week') return clampToYear(addDays(anchor, 7 * n), y)
  const d = parse(monthStart(anchor))
  d.setMonth(d.getMonth() + n, 1)
  return clampToYear(iso(d), y)
}
