// שינויים במבחן שפורסם (C1, #163): הודעות ההשפעה שמוצגות לפני שמירה, בלי תלות ברכיבי המסך.
// כל הטקסטים בלשון נקבה. ההשפעה עצמה מחושבת בשרת (`/events/{id}/change-date/preview`, `/cancel/preview`).

export type Note = { tone: 'plain' | 'warn'; text: string }

type Preview = {
  has_clash?: boolean
  rule_error?: string | null
  postpone_requests?: number
  approved_postponement_duties?: number
  makeups_on_new_day?: number
}

const plural = (n: number, one: string, many: string) => (n === 1 ? one : `${n} ${many}`)

/** מבחן חיצוני: הגוף החיצוני קובע, ולכן אין בקשת אישור. */
export const isExternal = (e: { type?: string }) => e.type === 'external_exam'

/** הקדמה: התאריך החדש מוקדם מהנוכחי (תאריכי ISO, השוואה מילולית). */
export const isAdvance = (current: string, next: string) => !!next && next < current

export function dateChangeNotes(e: { type?: string; date: string }, newDate: string, pv: Preview | null): Note[] {
  const out: Note[] = []
  if (!newDate || !pv || pv.rule_error) return out
  if (isAdvance(e.date, newDate)) {
    out.push({ tone: 'plain', text: 'זו הקדמה: התלמידות יקבלו הודעה במערכת וגם צינתוק.' })
  }
  if (isExternal(e)) {
    out.push({
      tone: 'plain',
      text: 'מבחן חיצוני: התאריך נקבע על ידי הגוף החיצוני, ולכן אין צורך באישור. מרכזות של מבחנים אחרים באותו יום יקבלו הודעה שצריך להעביר אותם.',
    })
  } else if (pv.has_clash) {
    out.push({ tone: 'warn', text: 'התאריך הישן נשאר בתוקף עד שהמרכזות מאשרות, והתלמידות לא רואות שינוי.' })
  }
  if (pv.postpone_requests) {
    out.push({ tone: 'warn', text: `${plural(pv.postpone_requests, 'בקשת דחייה אחת', 'בקשות דחייה')} של תלמידות על המבחן יתבטלו, והן יקבלו הודעה.` })
  }
  if (pv.approved_postponement_duties) {
    out.push({ tone: 'warn', text: `${plural(pv.approved_postponement_duties, 'חובת השלמה אחת', 'חובות השלמה')} בסיבה "דחייה מאושרת" יתבטלו.` })
  }
  if (pv.makeups_on_new_day) {
    out.push({
      tone: 'warn',
      text: `${plural(pv.makeups_on_new_day, 'תלמידה אחת', 'תלמידות')} משובצות ביום הזה להשלמה. הן יועברו אוטומטית ליום השלמה אחר, עם צינתוק.`,
    })
  }
  return out
}

export function cancelNotes(data: Preview | null): Note[] {
  const out: Note[] = []
  if (!data) return out
  if (data.postpone_requests) {
    out.push({ tone: 'warn', text: `${plural(data.postpone_requests, 'בקשת דחייה אחת', 'בקשות דחייה')} של תלמידות יתבטלו.` })
  }
  if (data.approved_postponement_duties) {
    out.push({ tone: 'warn', text: `${plural(data.approved_postponement_duties, 'חובת השלמה אחת', 'חובות השלמה')} בסיבה "דחייה מאושרת" יתבטלו, והתלמידות יקבלו הודעה.` })
  }
  return out
}

/** מה כתוב לה אחרי שמירת שינוי רשימה (התשובה של POST /events/{id}/participants). */
export function listChangeMessage(res: { added?: number[]; removed?: number[]; pending?: number[]; request_id?: number | null }): string {
  const parts: string[] = []
  if (res.added?.length) parts.push(`נוספו ${res.added.length}`)
  if (res.removed?.length) parts.push(`הוצאו ${res.removed.length}`)
  if (res.pending?.length) {
    parts.push(`${res.pending.length} ממתינות לאישור (התנגשות): הן יתווספו רק אחרי שהמרכזות יאשרו`)
  }
  return parts.length ? parts.join(' · ') : 'לא השתנה דבר'
}
