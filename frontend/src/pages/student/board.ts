// הלוח של התלמידה (S1 #149, V5): לוגיקה בלי תצוגה – לשוניות, טווח התצוגה (שבוע או חודש עברי) ודפדוף בתוך שנת הלימודים.
import type { components } from '../../generated/api-schema'
import { addDays, hebParts, MONTHS, parse, weekStart } from '../../dates'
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

/** הסמל של כל סוג פריט (בחלונית הפרטים). */
export const itemIcon = (it: BoardItem) =>
  it.kind === 'holiday' ? 'holiday' : it.kind.startsWith('makeup') ? 'makeup' : typeIcon(it.type)

/** סוג הסימון (צבע המרקר) של פריט: מבחן, ההשלמה שלי, הגשה ופרויקט, טיול ופעילות, מועד השלמה כללי (קו מקווקו), חג. */
export type Mark = 'exam' | 'mine' | 'sub' | 'act' | 'gen' | 'hol'
export function markOf(it: BoardItem): Mark {
  if (it.kind === 'holiday') return 'hol'
  if (it.kind === 'makeup_general') return 'gen'
  if (it.kind === 'makeup_mine') return 'mine'
  if (it.type === 'submission' || it.type === 'project') return 'sub'
  if (it.type === 'trip' || it.type === 'activity') return 'act'
  return 'exam'
}

/** החודש העברי של תאריך: היום הראשון והאחרון שלו (התאריך העברי רק מהעזרים ב-dates.ts). */
export function hebMonthRange(s: string): [string, string] {
  const p = hebParts(s)
  const first = addDays(s, 1 - p.day)
  let last = s
  while (hebParts(addDays(last, 1)).month === p.month) last = addDays(last, 1)
  return [first, last]
}

/** הימים שמוצגים: שבוע מיום ראשון, או שורות שלמות של החודש העברי (מיום ראשון שלפני היום הראשון ועד שבת שאחרי האחרון). */
export function viewDays(view: View, anchor: string): string[] {
  if (view === 'week') return Array.from({ length: 7 }, (_, i) => addDays(weekStart(anchor), i))
  const [first, last] = hebMonthRange(anchor)
  const start = weekStart(first)
  const span = Math.round((parse(last).getTime() - parse(start).getTime()) / 864e5) + 1
  return Array.from({ length: Math.ceil(span / 7) * 7 }, (_, i) => addDays(start, i))
}

/** הטווח שהתצוגה מכסה בפועל (בחודש: מהיום הראשון של החודש העברי ועד האחרון). */
export function viewRange(view: View, anchor: string): [string, string] {
  if (view === 'week') return [weekStart(anchor), addDays(weekStart(anchor), 6)]
  return hebMonthRange(anchor)
}

export const clampToYear = (d: string, y: Year) => (d < y.start ? y.start : d > y.end ? y.end : d)

/** דפדוף לאורך שנת הלימודים הנוכחית בלבד (עסקי §5.2.1). */
export const canPrev = (view: View, anchor: string, y: Year) => viewRange(view, anchor)[0] > y.start
export const canNext = (view: View, anchor: string, y: Year) => viewRange(view, anchor)[1] < y.end

export function move(view: View, anchor: string, n: number, y: Year): string {
  if (view === 'week') return clampToYear(addDays(anchor, 7 * n), y)
  let d = anchor
  for (let i = 0; i < Math.abs(n); i++) {
    const [first, last] = hebMonthRange(d)
    d = n > 0 ? addDays(last, 1) : addDays(first, -1)
  }
  return clampToYear(d, y)
}

/** הטווח הלועזי לכותרת שבוע: "20–26 בדצמבר 2026", או "28 בדצמבר 2026 – 3 בינואר 2027" כשהשבוע חוצה חודש. */
export function gregRange(from: string, to: string): string {
  const a = parse(from)
  const b = parse(to)
  if (a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth()) return `${a.getDate()}–${b.getDate()} ב${MONTHS[b.getMonth()]} ${b.getFullYear()}`
  const one = (d: Date, year: boolean) => `${d.getDate()} ב${MONTHS[d.getMonth()]}${year ? ' ' + d.getFullYear() : ''}`
  return `${one(a, a.getFullYear() !== b.getFullYear())} – ${one(b, true)}`
}

/** הטווח הלועזי של חודש עברי, לכותרת הקטנה: "דצמבר 2026 – ינואר 2027". */
export function gregMonths(from: string, to: string): string {
  const a = parse(from)
  const b = parse(to)
  const x = `${MONTHS[a.getMonth()]} ${a.getFullYear()}`
  const y = `${MONTHS[b.getMonth()]} ${b.getFullYear()}`
  return x === y ? x : `${x} – ${y}`
}

/** מה שמופיע בלוח: אירוע או השלמה שממתינים לאישור המרכזת לא מוצגים בלוח כלל (רק ב"הבקשות שלי" וב"ההשלמות שלי"), עד שהמרכזת מאשרת. */
export const boardVisible = (items: BoardItem[]) => items.filter((i) => !i.pending)
