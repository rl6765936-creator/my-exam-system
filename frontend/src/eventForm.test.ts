// טופס אירוע לפי סוג (עסקי §9.1, §5.1.3) – משימה 059.
import { describe, expect, it } from 'vitest'
import { EVENT_FORM_TYPES, durationText, emptyEventForm, eventFieldsFor, formToRequest, hoursToMinutes, minutesToHours, moveRulesText, validateEventForm, type EventFormValues } from './eventForm'

const filled = (type: string, extra: Partial<EventFormValues> = {}): EventFormValues => ({
  ...emptyEventForm(),
  type, title: 'מבחן', group: 'specialization:1', date: '2027-03-10', time: '09:00',
  prep_start: '2027-02-20', duration_hours: 1.5, teacher_name: 'רחל', description: 'תיאור',
  fixed: false, blocked_before: 2, blocked_after: 1, postponable: true, max_postpone_days: 5, allow_advance: true,
  ...extra,
})

describe('השדות של כל סוג', () => {
  it('ששת הסוגים של הטופס, בשמות של השרת', () => {
    expect([...EVENT_FORM_TYPES].sort()).toEqual(['activity', 'external_exam', 'internal_exam', 'project', 'submission', 'trip'])
  })

  it('מבחן פנימי: ימים חסומים ושדות דחייה, בלי תקופת הכנה', () => {
    expect(eventFieldsFor('internal_exam')).toEqual({ subject: true, prepStart: false, blockedDays: true, postpone: 'editable', fixedLocked: false })
  })

  it('מבחן חיצוני: קבוע אוטומטית, ושדות הדחייה נעולים', () => {
    expect(eventFieldsFor('external_exam')).toEqual({ subject: true, prepStart: false, blockedDays: true, postpone: 'locked', fixedLocked: true })
  })

  it('הגשה ופרויקט: תקופת הכנה ודחייה, בלי ימים חסומים', () => {
    for (const t of ['submission', 'project'])
      expect(eventFieldsFor(t)).toEqual({ subject: true, prepStart: true, blockedDays: false, postpone: 'editable', fixedLocked: false })
  })

  it('טיול ופעילות: בלי שדות דחייה, בלי מקצוע', () => {
    for (const t of ['trip', 'activity'])
      expect(eventFieldsFor(t)).toEqual({ subject: false, prepStart: false, blockedDays: false, postpone: 'hidden', fixedLocked: false })
  })
})

describe('מה נשלח לשרת', () => {
  it('מבחן חיצוני נשלח קבוע ובלי דחייה, גם אם סומן אחרת', () => {
    const r = formToRequest(filled('external_exam'))
    expect(r).toMatchObject({ fixed: true, postponable: false, max_postpone_days: null, allow_advance: false, prep_start: null })
  })

  it('טיול: בלי דחייה ובלי ימים חסומים', () => {
    const r = formToRequest(filled('trip'))
    expect(r).toMatchObject({ postponable: false, max_postpone_days: null, allow_advance: false, blocked_before: 0, blocked_after: 0 })
    expect(r.duration_minutes).toBe(90)
  })

  it('פרויקט שומר תחילת תקופת הכנה', () => {
    expect(formToRequest(filled('project')).prep_start).toBe('2027-02-20')
  })

  it('"אחרי" ריק נשלח כ-0', () => {
    expect(formToRequest(filled('internal_exam', { blocked_after: '' })).blocked_after).toBe(0)
  })
})

describe('בדיקת שדות חובה וטווחים', () => {
  it('טופס מלא תקין לכל סוג', () => {
    for (const t of EVENT_FORM_TYPES) expect(validateEventForm(filled(t))).toEqual({})
  })

  it('שם, קבוצה, תאריך ושעה הם חובה', () => {
    const e = validateEventForm(filled('trip', { title: ' ', group: '', date: '', time: '' }))
    expect(Object.keys(e).sort()).toEqual(['date', 'group', 'time', 'title'])
  })

  it('ימים חסומים לפני: חובה במבחן בלבד', () => {
    expect(validateEventForm(filled('internal_exam', { blocked_before: '' })).blocked_before).toBeTruthy()
    expect(validateEventForm(filled('submission', { blocked_before: '' }))).toEqual({})
  })

  it('מספרים שליליים ואפס ימי דחייה נדחים', () => {
    expect(validateEventForm(filled('internal_exam', { blocked_after: -1 })).blocked_after).toBeTruthy()
    expect(validateEventForm(filled('internal_exam', { max_postpone_days: 0 })).max_postpone_days).toBeTruthy()
    expect(validateEventForm(filled('internal_exam', { duration_hours: 0 })).duration_hours).toBeTruthy()
  })

  it('תחילת תקופת הכנה אחרי המועד נדחית', () => {
    expect(validateEventForm(filled('project', { prep_start: '2027-04-01' })).prep_start).toBeTruthy()
    expect(validateEventForm(filled('internal_exam', { prep_start: '2027-04-01' }))).toEqual({})
  })
})

describe('U3: משך משוער, הקדמה וחלק מהכיתה', () => {
  it('המשך מוזן בשעות ונשלח בדקות', () => {
    expect(formToRequest(filled('internal_exam', { duration_hours: 1.5 })).duration_minutes).toBe(90)
    expect(formToRequest(filled('internal_exam', { duration_hours: '' })).duration_minutes).toBeNull()
    expect(hoursToMinutes(0.25)).toBe(15)
    expect(minutesToHours(90)).toBe(1.5)
    expect(minutesToHours(null)).toBe('')
  })

  it('מקסימום ימי הקדמה נשלח רק כשמותר להקדים', () => {
    expect(formToRequest(filled('internal_exam', { max_advance_days: 3 })).max_advance_days).toBe(3)
    expect(formToRequest(filled('internal_exam', { allow_advance: false, max_advance_days: 3 })).max_advance_days).toBeNull()
    expect(formToRequest(filled('external_exam', { max_advance_days: 3 })).max_advance_days).toBeNull()
    expect(validateEventForm(filled('internal_exam', { max_advance_days: 0 })).max_advance_days).toBeTruthy()
    expect(validateEventForm(filled('internal_exam', { max_advance_days: '' })).max_advance_days).toBeUndefined()
  })

  it('מבחן לחלק מהכיתה – רק במבחן', () => {
    expect(formToRequest(filled('internal_exam', { partial_class: true })).partial_class).toBe(true)
    expect(formToRequest(filled('external_exam', { partial_class: true })).partial_class).toBe(true)
    expect(formToRequest(filled('trip', { partial_class: true })).partial_class).toBe(false)
  })

  it('טקסטים לתצוגה', () => {
    expect(durationText(60)).toBe('שעה')
    expect(durationText(90)).toBe('1.5 שעות')
    expect(durationText(null)).toBeNull()
    expect(moveRulesText({ postponable: true, max_postpone_days: 5, allow_advance: true, max_advance_days: 2 }))
      .toBe('אפשר לבקש דחייה עד 5 ימי לימודים · מותר להקדים עד 2 ימי לימודים')
    expect(moveRulesText({ postponable: false, allow_advance: true })).toBe('לא ניתן לבקש דחייה · מותר להקדים')
    expect(moveRulesText({ postponable: false, allow_advance: false })).toBe('לא ניתן לבקש דחייה')
  })
})
