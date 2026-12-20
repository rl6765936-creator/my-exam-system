import { describe, expect, it } from 'vitest'
import { cancelNotes, dateChangeNotes, isAdvance, isExternal, listChangeMessage } from './publishedChanges'

const exam = { type: 'internal_exam', date: '2027-01-10' }

describe('שינוי תאריך (C1)', () => {
  it('הקדמה מזוהה לפי התאריך החדש', () => {
    expect(isAdvance('2027-01-10', '2027-01-07')).toBe(true)
    expect(isAdvance('2027-01-10', '2027-01-12')).toBe(false)
    expect(isAdvance('2027-01-10', '')).toBe(false)
  })

  it('הקדמה: הודעה במערכת וגם צינתוק', () => {
    const notes = dateChangeNotes(exam, '2027-01-07', {})
    expect(notes.map((n) => n.text).join(' ')).toContain('צינתוק')
    expect(dateChangeNotes(exam, '2027-01-12', {})).toEqual([])
  })

  it('התנגשות: התאריך הישן נשאר בתוקף עד האישור', () => {
    const [n] = dateChangeNotes(exam, '2027-01-12', { has_clash: true })
    expect(n.text).toContain('התאריך הישן נשאר בתוקף')
  })

  it('מבחן חיצוני: בלי בקשת אישור, גם כשיש התנגשות', () => {
    const ext = { type: 'external_exam', date: '2027-01-10' }
    expect(isExternal(ext)).toBe(true)
    const texts = dateChangeNotes(ext, '2027-01-12', { has_clash: true }).map((n) => n.text).join(' ')
    expect(texts).toContain('הגוף החיצוני')
    expect(texts).not.toContain('נשאר בתוקף')
  })

  it('בקשות דחייה, חובות והשלמות שיושפעו', () => {
    const texts = dateChangeNotes(exam, '2027-01-12', {
      postpone_requests: 2, approved_postponement_duties: 1, makeups_on_new_day: 3,
    }).map((n) => n.text)
    expect(texts[0]).toContain('2 בקשות דחייה')
    expect(texts[1]).toContain('חובת השלמה אחת')
    expect(texts[2]).toContain('3 תלמידות')
  })

  it('שגיאת כלל מהשרת: אין הודעות השפעה', () => {
    expect(dateChangeNotes(exam, '2027-01-07', { rule_error: 'לא מותר להקדים' })).toEqual([])
  })
})

describe('ביטול ושינוי רשימה (C1)', () => {
  it('ביטול מציג מה יתבטל', () => {
    expect(cancelNotes(null)).toEqual([])
    expect(cancelNotes({})).toEqual([])
    const texts = cancelNotes({ postpone_requests: 1, approved_postponement_duties: 2 }).map((n) => n.text)
    expect(texts[0]).toContain('בקשת דחייה אחת')
    expect(texts[1]).toContain('2 חובות השלמה')
  })

  it('שינוי רשימה: מי נוספה, הוצאה וממתינה לאישור', () => {
    expect(listChangeMessage({ added: [1], removed: [2, 3], pending: [4] })).toBe(
      'נוספו 1 · הוצאו 2 · 1 ממתינות לאישור (התנגשות): הן יתווספו רק אחרי שהמרכזות יאשרו')
    expect(listChangeMessage({})).toBe('לא השתנה דבר')
  })
})
