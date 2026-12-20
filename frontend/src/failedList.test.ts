// רשימת מי שלא עברה (U1 #184): פענוח ת"ז והתאמה למשתתפות.
import { describe, expect, it } from 'vitest'
import { matchFailed, nidKey, parseNationalIds } from './failedList'

const r = (id: number, nid: string, status: string) => ({ student_id: id, name: `ת${id}`, national_id: nid, status })

describe('רשימת מי שלא עברה', () => {
  it('מפרקת שורות, פסיקים ורווחים', () => {
    expect(parseNationalIds(' 123\n456, 789 ;\n\n')).toEqual(['123', '456', '789'])
  })

  it('משווה בלי אפסים מובילים ובלי תווים שאינם ספרות', () => {
    expect(nidKey('012-345')).toBe('12345')
  })

  it('מחלקת: נכחו, לא נכחו ולא מוכרות; כפילות נספרת פעם אחת', () => {
    const rows = [r(1, '011111111', 'present'), r(2, '222222222', 'absent'), r(3, '333333333', 'postponed')]
    const m = matchFailed(['11111111', '011111111', '222222222', '333333333', '999'], rows)
    expect(m.matched.map((x) => x.student_id)).toEqual([1])
    expect(m.notPresent.map((x) => x.student_id)).toEqual([2, 3])
    expect(m.unknown).toEqual(['999'])
  })
})
