// שרשרת החלפות (C2, #166): טיפוסים ושורות הסיכום של התחזית. החישוב עצמו בשרת (`services/chain.py`).
// כל הטקסטים בלשון נקבה.

export type ChainStep = {
  event_id: number; title: string; from: string; to: string; coordinator: string | null; students: number
}
export type KodeshMakeup = {
  event_id: number; title: string; date?: string | null; coordinator: string | null; students: number; can_return: boolean
}
export type ChainOption = {
  steps: ChainStep[]; kodesh_makeups: KodeshMakeup[]; exams: number; coordinators: string[]; approvers: string[]
  students: number
}

/** הצעדים וההשלמות כפי שדף הבקשה מקבל מ-`GET /approvals/{id}` (שדה `chain`). */
export type ChainRequestView = { steps: ChainStep[]; kodesh_makeups: KodeshMakeup[]; fail_reason?: string | null }

const plural = (n: number, one: string, many: string) => (n === 1 ? one : `${n} ${many}`)

/** תחזית השרשרת: כמה מבחנים, כמה תלמידות, ומי צריכה לאשר. */
export function chainForecast(c: ChainOption): string {
  const who = c.approvers.length ? `מאשרות: ${c.approvers.join(', ')}` : 'אין מרכזת נוספת שצריכה לאשר'
  return `${plural(c.exams, 'מבחן אחד', 'מבחנים')} · ${plural(c.students, 'תלמידה אחת', 'תלמידות')} · ${who}`
}

/** מבחן קודש לא זז: התלמידות עוברות להשלמה שלו, ואם השעות מאפשרות – הן יכולות לבחור לחזור ליום המקורי. */
export function kodeshNote(k: KodeshMakeup, shortDate: (iso: string) => string): string {
  const day = k.date ? ` ב-${shortDate(k.date)}` : ''
  const base = `${plural(k.students, 'תלמידה אחת', 'תלמידות')} עם ${k.title}${day} יעברו להשלמה של מבחן הקודש (מבחן קודש לא זז)`
  return k.can_return ? `${base}. השעות מאפשרות לעשות את שני המבחנים, ולכן הן יוכלו לבחור לחזור ליום המקורי.` : `${base}.`
}

export const CHAIN_WAIT_NOTE = 'שום דבר לא זז עד שכל המרכזות שמבחן שלהן מושפע מאשרות. אם אחת מסרבת, נחפש פתרון אחר.'
