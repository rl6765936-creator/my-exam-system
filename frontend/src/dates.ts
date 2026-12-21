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

// ---------------- תאריך עברי (FIX80, החלטה 1520) ----------------
// בכל המערכת התאריך עברי באותיות ("י׳ טבת תשפ״ז"), ולידו הלועזי בקטן. ברכיב: <HDate> (components/HDate.tsx).
// בטקסט רגיל (כותרת, הודעה, אפשרות ברשימה) אי אפשר "קטן", ולכן הלועזי בא בסוגריים: short / long / dateTime.
// היום, החודש והשנה העבריים מגיעים מ-Intl (לוח עברי), ומומרים כאן לאותיות.
const hebNum = new Intl.DateTimeFormat('en-u-ca-hebrew-nu-latn', { day: 'numeric', year: 'numeric' })
const hebMonthName = new Intl.DateTimeFormat('he-IL-u-ca-hebrew', { month: 'long' })

const LETTERS: [number, string][] = [[400, 'ת'], [300, 'ש'], [200, 'ר'], [100, 'ק'], [90, 'צ'], [80, 'פ'], [70, 'ע'], [60, 'ס'],
  [50, 'נ'], [40, 'מ'], [30, 'ל'], [20, 'כ'], [10, 'י'], [9, 'ט'], [8, 'ח'], [7, 'ז'], [6, 'ו'], [5, 'ה'], [4, 'ד'], [3, 'ג'], [2, 'ב'], [1, 'א']]

/** מספר באותיות, עם גרש או גרשיים: 1 ← א׳, 15 ← ט״ו, 5787 ← תשפ״ז (בלי האלפים). */
export function gematria(num: number): string {
  let n = num % 1000
  let out = ''
  for (const [value, letter] of LETTERS) {
    if (value < 100 && (n % 100 === 15 || n % 100 === 16)) { // ט״ו, ט״ז ולא י״ה, י״ו
      out += n % 100 === 15 ? 'טו' : 'טז'
      break
    }
    while (n >= value) { out += letter; n -= value }
  }
  return out.length === 1 ? out + '׳' : out.slice(0, -1) + '״' + out.slice(-1)
}

const hebCache = new Map<string, { day: number; month: string; year: number }>()
/** היום, שם החודש והשנה העבריים של תאריך YYYY-MM-DD. */
export function hebParts(s: string) {
  const key = s.slice(0, 10)
  let p = hebCache.get(key)
  if (!p) {
    const d = parse(key)
    d.setHours(12) // באמצע היום, רחוק ממעבר שעון קיץ
    const parts = Object.fromEntries(hebNum.formatToParts(d).map((x) => [x.type, x.value]))
    p = { day: Number(parts.day), month: hebMonthName.format(d), year: Number(parts.year) }
    hebCache.set(key, p)
  }
  return p
}

/** "י׳ טבת", ועם שנה "י׳ טבת תשפ״ז". */
export const hebDate = (s: string, withYear = false) => {
  const p = hebParts(s)
  return `${gematria(p.day)} ${p.month}${withYear ? ' ' + gematria(p.year) : ''}`
}
/** היום בחודש העברי בלבד ("י׳"), למשבצת בתצוגת חודש. */
export const hebDay = (s: string) => gematria(hebParts(s).day)
/** "טבת תשפ״ז", לכותרת של תצוגת חודש. */
export const hebMonthTitle = (s: string) => {
  const p = hebParts(s)
  return `${p.month} ${gematria(p.year)}`
}
/** החודשים העבריים שבטווח, לכותרת של חודש לועזי בלוח: "טבת תשפ״ז", "כסלו–טבת תשפ״ז" או "אלול תשפ״ו–תשרי תשפ״ז". */
export const hebMonths = (from: string, to: string) => {
  const a = hebParts(from)
  const b = hebParts(to)
  if (a.year !== b.year) return `${hebMonthTitle(from)}–${hebMonthTitle(to)}`
  return a.month === b.month ? hebMonthTitle(to) : `${a.month}–${b.month} ${gematria(b.year)}`
}
/** היום האחרון בחודש הלועזי של התאריך. */
export const monthEnd = (s: string) => {
  const d = parse(s)
  return iso(new Date(d.getFullYear(), d.getMonth() + 1, 0))
}
/** טווח עברי לכותרת שבוע: "י׳–ט״ז טבת", או "כ״ו כסלו – ב׳ טבת" כשהשבוע עובר חודש. */
export const hebRange = (from: string, to: string) => {
  const a = hebParts(from)
  const b = hebParts(to)
  return a.month === b.month ? `${gematria(a.day)}–${gematria(b.day)} ${b.month}` : `${hebDate(from)} – ${hebDate(to)}`
}

/** הלועזי הקטן שליד העברי: "20.12", ובמלואו "20.12.26". */
export const greg = (s: string) => {
  const d = parse(s)
  return `${d.getDate()}.${d.getMonth() + 1}`
}
export const gregFull = (s: string) => `${greg(s)}.${String(parse(s).getFullYear() % 100).padStart(2, '0')}`
const hhmm = (d: Date) => `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`

/** טקסט: "י׳ טבת (20.12)". ברכיב: <HDate d={s} />. */
export const short = (s?: string | null) => (s ? `${hebDate(s)} (${greg(s)})` : '')
/** טקסט: "יום ראשון, י׳ טבת תשפ״ז (20.12.26)". ברכיב: <HDate d={s} long />. */
export const long = (s?: string | null) => (s ? `יום ${WEEKDAYS[parse(s).getDay()]}, ${hebDate(s, true)} (${gregFull(s)})` : '')
export const dayName = (s: string) => WEEKDAYS[parse(s).getDay()]
/** חלקי התאריך והשעה של חותמת זמן, לפי שעון המכשיר. */
export const dateTimeParts = (s: string) => {
  const d = new Date(s)
  return { day: iso(d), time: hhmm(d) }
}
/** טקסט: "י׳ טבת 14:05 (20.12)". ברכיב: <HDate at={s} />. */
export const dateTime = (s?: string | null) => {
  if (!s) return ''
  const { day, time } = dateTimeParts(s)
  return `${hebDate(day)} ${time} (${greg(day)})`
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
