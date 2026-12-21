// FIX70 (#358): הכיתוב "ברוכה הבאה לשנת ..." לא קבוע בקוד – שם השנה מגיע מהשרת בכניסה.
import { describe, expect, it } from 'vitest'
import { T } from './texts'

describe('ברוכה הבאה לשנה החדשה', () => {
  it('שם השנה מהשרת', () => {
    expect(T.coordinatorHome.newYear('תשפ"ח')).toBe('ברוכה הבאה לשנת תשפ"ח')
  })
  it('בלי שם (כניסה ישנה): בלי שנה קבועה', () => {
    expect(T.coordinatorHome.newYear(null)).toBe('ברוכה הבאה לשנת הלימודים החדשה')
    expect(T.coordinatorHome.newYear(null)).not.toContain('תשפ')
  })
})
