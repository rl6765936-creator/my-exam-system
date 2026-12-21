import type { InputHTMLAttributes } from 'react'
import { MONTHS, WEEKDAYS, dateTimeParts, greg, gregFull, hebDate, hebMonths, hebRange, monthEnd, monthStart, parse } from '../dates'

/** תאריך עברי באותיות, ולידו הלועזי בקטן ובאפור (FIX80, החלטה 1520).
 *  <HDate d="2026-12-20" />        ← י׳ טבת  20.12
 *  <HDate d="2026-12-20" year />   ← י׳ טבת תשפ״ז  20.12.26
 *  <HDate d="2026-12-20" long />   ← יום ראשון, י׳ טבת תשפ״ז  20.12.26
 *  <HDate at="2026-12-20T14:05" /> ← י׳ טבת 14:05  20.12 (חותמת זמן, לפי שעון המכשיר) */
export function HDate({ d, at, long, year }: { d?: string | null; at?: string | null; long?: boolean; year?: boolean }) {
  if (at) {
    const { day, time } = dateTimeParts(at)
    return <span className="hdate">{hebDate(day)} <span className="num">{time}</span> <small className="greg">{greg(day)}</small></span>
  }
  if (!d) return null
  const full = long || year
  return (
    <span className="hdate">
      {long && `יום ${WEEKDAYS[parse(d).getDay()]}, `}{hebDate(d, full)} <small className="greg">{full ? gregFull(d) : greg(d)}</small>
    </span>
  )
}

/** שדה תאריך: לוח השנה של הדפדפן נשאר לועזי, ומתחת לשדה מוצג התאריך העברי של הבחירה.
 *  התאריך העברי מוצג דרך CSS (data-heb), כדי שלא ייכנס לשם של השדה (התווית שעוטפת אותו). */
export function DateInput(props: Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>) {
  const v = typeof props.value === 'string' ? props.value : ''
  return (
    <span className="date-input" data-heb={/^\d{4}-\d{2}-\d{2}$/.test(v) ? hebDate(v, true) : undefined}>
      <input type="date" {...props} />
    </span>
  )
}

/** כותרת של תקופה בלוח. שבוע: "י׳–ט״ז טבת" ולידו "20.12–26.12". חודש (לועזי): "כסלו–טבת תשפ״ז" ולידו "דצמבר 2026". */
export function HPeriod({ from, to, month }: { from: string; to: string; month?: boolean }) {
  if (month) {
    const d = parse(from)
    return <span className="hdate">{hebMonths(monthStart(from), monthEnd(from))} <small className="greg">{MONTHS[d.getMonth()]} {d.getFullYear()}</small></span>
  }
  return <span className="hdate">{hebRange(from, to)} <small className="greg">{greg(from)}–{greg(to)}</small></span>
}
