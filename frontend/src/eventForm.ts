// טופס אירוע: אילו שדות שייכים לכל סוג, בדיקת השדות, ומה נשלח לשרת (עסקי §9.1, §5.1.3; משימה 059).
// אותם כללים נאכפים גם בשרת (backend/app/services/events.normalize_fields, החלטה 181). שינוי כאן – גם שם.

export const EVENT_FORM_TYPES = ['internal_exam', 'external_exam', 'submission', 'project', 'trip', 'activity'] as const

const EXAMS = ['internal_exam', 'external_exam']
const PREP_START = ['submission', 'project'] // "תחילת תקופת הכנה: פרויקט ועבודה"
const POSTPONE_EDITABLE = ['internal_exam', 'submission', 'project'] // חיצוני: נעול; טיול ופעילות: בלי

export type EventFields = {
  subject: boolean
  prepStart: boolean
  blockedDays: boolean // ימים חסומים לפני / אחרי ו"מבחן לחלק מהכיתה" – רק במבחנים
  postpone: 'editable' | 'locked' | 'hidden' // ניתן לדחייה, מקסימום ימי דחייה, מותר להקדים ועד כמה ימים
  fixedLocked: boolean // מבחן חיצוני = קבוע אוטומטית
}

export function eventFieldsFor(type: string): EventFields {
  const exam = EXAMS.includes(type)
  return {
    subject: exam || PREP_START.includes(type),
    prepStart: PREP_START.includes(type),
    blockedDays: exam,
    postpone: POSTPONE_EDITABLE.includes(type) ? 'editable' : type === 'external_exam' ? 'locked' : 'hidden',
    fixedLocked: type === 'external_exam',
  }
}

type Num = number | ''

export type EventFormValues = {
  type: string; title: string; subject_id: Num; group: string; date: string; time: string; prep_start: string
  duration_hours: Num; teacher_name: string; description: string; internal_notes: string; fixed: boolean
  blocked_before: Num; blocked_after: Num; postponable: boolean; max_postpone_days: Num; allow_advance: boolean
  max_advance_days: Num; partial_class: boolean
}

export const emptyEventForm = (): EventFormValues => ({
  type: 'internal_exam', title: '', subject_id: '', group: '', date: '', time: '09:00', prep_start: '',
  duration_hours: '', teacher_name: '', description: '', internal_notes: '', fixed: false,
  blocked_before: 1, blocked_after: 0, postponable: true, max_postpone_days: '', allow_advance: false,
  max_advance_days: '', partial_class: false,
})

/** משך משוער: בטופס בשעות (1.5 = שעה וחצי), בשרת בדקות (U3 #186). */
export const hoursToMinutes = (h: number | null): number | null => (h === null ? null : Math.round(h * 60))
export const minutesToHours = (m: number | null | undefined): Num => (m ? Math.round((m / 60) * 100) / 100 : '')

const num = (v: Num): number | null => (v === '' || v === null || v === undefined ? null : Number(v))

/** שגיאות לפי שדה, בעברית. אובייקט ריק = תקין. */
export function validateEventForm(f: EventFormValues): Partial<Record<keyof EventFormValues, string>> {
  const fl = eventFieldsFor(f.type)
  const e: Partial<Record<keyof EventFormValues, string>> = {}
  if (!f.title.trim()) e.title = 'חובה למלא שם או מקצוע'
  if (!f.group) e.group = 'חובה לבחור קבוצה'
  if (!f.date) e.date = 'חובה לבחור תאריך'
  if (!f.time) e.time = 'חובה לבחור שעה'
  if (fl.prepStart && f.prep_start && f.date && f.prep_start > f.date) e.prep_start = 'תחילת תקופת ההכנה צריכה להיות לפני המועד'
  const dur = num(f.duration_hours)
  if (dur !== null && !(dur > 0)) e.duration_hours = 'משך בשעות, מספר חיובי (למשל 1.5)'
  if (fl.blockedDays) {
    const before = num(f.blocked_before)
    const after = num(f.blocked_after)
    if (before === null) e.blocked_before = 'חובה במבחן (אפשר 0)'
    else if (before < 0) e.blocked_before = 'לא יכול להיות שלילי'
    if (after !== null && after < 0) e.blocked_after = 'לא יכול להיות שלילי'
  }
  const max = num(f.max_postpone_days)
  if (fl.postpone === 'editable' && f.postponable && max !== null && max < 1) e.max_postpone_days = 'לפחות יום לימודים אחד'
  const adv = num(f.max_advance_days)
  if (fl.postpone === 'editable' && f.allow_advance && adv !== null && adv < 1) e.max_advance_days = 'לפחות יום לימודים אחד'
  return e
}

/** השדות של האירוע כפי שנשלחים ל-POST /events ול-PUT /events/{id}. שדות שלא שייכים לסוג מתאפסים. */
export function formToRequest(f: EventFormValues) {
  const fl = eventFieldsFor(f.type)
  const [gt, gid] = f.group.split(':')
  const postponable = fl.postpone === 'editable' && f.postponable
  return {
    type: f.type, title: f.title.trim(), subject_id: fl.subject ? f.subject_id || null : null,
    group_type: gt, group_id: gid ? Number(gid) : null, date: f.date, time: f.time,
    prep_start: fl.prepStart ? f.prep_start || null : null,
    duration_minutes: hoursToMinutes(num(f.duration_hours)), teacher_name: f.teacher_name.trim() || null,
    description: f.description || null, internal_notes: f.internal_notes || null,
    fixed: fl.fixedLocked ? true : f.fixed,
    blocked_before: fl.blockedDays ? num(f.blocked_before) ?? 0 : 0,
    blocked_after: fl.blockedDays ? num(f.blocked_after) ?? 0 : 0,
    postponable, max_postpone_days: postponable ? num(f.max_postpone_days) : null,
    allow_advance: fl.postpone === 'editable' ? f.allow_advance : false,
    max_advance_days: fl.postpone === 'editable' && f.allow_advance ? num(f.max_advance_days) : null,
    partial_class: fl.blockedDays ? f.partial_class : false,
  }
}

/** "שעה וחצי" וכו' – המשך המשוער בשעות, לתצוגה (U3). */
export function durationText(minutes: number | null | undefined): string | null {
  if (!minutes) return null
  const h = Math.round((minutes / 60) * 100) / 100
  return h === 1 ? 'שעה' : `${h} שעות`
}

/** כללי ההזזה של אירוע, לתצוגה: דחייה (ועד כמה) והקדמה (ועד כמה). */
export function moveRulesText(e: { postponable?: boolean; max_postpone_days?: number | null; allow_advance?: boolean; max_advance_days?: number | null }): string {
  const upTo = (n?: number | null) => (n ? ` עד ${n} ימי לימודים` : '')
  const postpone = e.postponable ? `אפשר לבקש דחייה${upTo(e.max_postpone_days)}` : 'לא ניתן לבקש דחייה'
  return e.allow_advance ? `${postpone} · מותר להקדים${upTo(e.max_advance_days)}` : postpone
}
