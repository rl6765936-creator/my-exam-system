import { describe, expect, it } from 'vitest'
import { T } from './texts'

describe('ריבוי בעברית: 1 לא מוצג בצורת רבים', () => {
  it('נבחנות', () => {
    expect(T.sessions.examineesCount(1)).toBe('נבחנת אחת')
    expect(T.sessions.examineesCount(2)).toBe('2 נבחנות')
  })
  it('התראות שלא נקראו', () => {
    expect(T.app.unreadCount(1)).toBe('התראה אחת שלא נקראה')
    expect(T.app.unreadCount(3)).toBe('3 התראות שלא נקראו')
  })
})
