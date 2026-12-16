// עזרי תאריכים. התאריכים מגיעים מהשרת כ-YYYY-MM-DD (שעון ישראל).
export const WEEKDAYS = ['ראשון', 'שני', 'שלישי', 'רביעי', 'חמישי', 'שישי', 'שבת']
export const WD_SHORT = ['א׳', 'ב׳', 'ג׳', 'ד׳', 'ה׳', 'ו׳', 'ש׳']
export const MONTHS = ['ינואר', 'פברואר', 'מרץ', 'אפריל', 'מאי', 'יוני', 'יולי', 'אוגוסט', 'ספטמבר', 'אוקטובר', 'נובמבר', 'דצמבר']

export const parse = (s: string) => {
  const [y, m, d] = s.slice(0, 10).split('-').map(Number)
  return new Date(y, m - 1, d)
}
export const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
export const todayIso = () => iso(new Date())
export const addDays = (s: string, n: number) => {
  const d = parse(s)
  d.setDate(d.getDate() + n)
  return iso(d)
}
export const weekStart = (s: string) => addDays(s, -parse(s).getDay())
export const monthStart = (s: string) => s.slice(0, 8) + '01'

const heb = new Intl.DateTimeFormat('he-IL-u-ca-hebrew', { day: 'numeric', month: 'long' })
const hebFull = new Intl.DateTimeFormat('he-IL-u-ca-hebrew', { day: 'numeric', month: 'long', year: 'numeric' })
export const hebDate = (s: string, withYear = false) => (withYear ? hebFull : heb).format(parse(s))

export const short = (s?: string | null) => {
  if (!s) return ''
  const d = parse(s)
  return `${d.getDate()}.${d.getMonth() + 1}`
}
export const long = (s?: string | null) => {
  if (!s) return ''
  const d = parse(s)
  return `יום ${WEEKDAYS[d.getDay()]}, ${d.getDate()}.${d.getMonth() + 1}.${d.getFullYear()}`
}
export const dayName = (s: string) => WEEKDAYS[parse(s).getDay()]
export const dateTime = (s?: string | null) => {
  if (!s) return ''
  const d = new Date(s)
  return `${d.getDate()}.${d.getMonth() + 1} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

/** "נותרו 5 שעות" / "מחר" / "בעוד 4 ימים" */
export function dueLabel(dueAt?: string | null): { text: string; hot: boolean } | null {
  if (!dueAt) return null
  const ms = new Date(dueAt).getTime() - Date.now()
  const h = ms / 3600000
  if (h < 0) return { text: 'עבר המועד', hot: true }
  if (h < 24) return { text: h < 1 ? 'פחות משעה' : `נותרו ${Math.floor(h)} שעות`, hot: h < 12 }
  const days = Math.round(h / 24)
  return { text: days === 1 ? 'מחר' : `בעוד ${days} ימים`, hot: false }
}
