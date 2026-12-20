import { describe, expect, it } from 'vitest'
import { hasEventLink, kindLabel, shouldShowUpdates, unreadUpdates, type UpdateNotice } from './updates'

const n = (over: Partial<UpdateNotice>): UpdateNotice => ({
  id: 1, kind: 'event_new', title: 'מבחן חדש', body: null, link: '/me?event=1', read: false,
  created_at: '2027-01-14T10:00:00', ...over,
})

describe('חלונית העדכונים: הלוגיקה', () => {
  it('קופצת רק כשיש עדכונים שלא נקראו, ורק פעם אחת בכניסה', () => {
    expect(shouldShowUpdates([], false)).toBe(false)
    expect(shouldShowUpdates([n({ read: true })], false)).toBe(false)
    expect(shouldShowUpdates([n({})], false)).toBe(true)
    expect(shouldShowUpdates([n({})], true)).toBe(false)
  })

  it('מציגה רק לא נקראו, החדשים ראשונים', () => {
    const list = unreadUpdates([n({ id: 1, created_at: '2027-01-13T09:00:00' }), n({ id: 2, read: true }),
      n({ id: 3, created_at: '2027-01-14T09:00:00' })])
    expect(list.map((x) => x.id)).toEqual([3, 1])
  })

  it('תווית לכל סוג עדכון, כולל הסוגים של שינוי מבחן שפורסם, וסוג לא מוכר הוא "עדכון"', () => {
    expect(kindLabel('event_new')).toBe('אירוע חדש')
    expect(kindLabel('event_moved')).toBe('הוזז')
    expect(kindLabel('event_cancelled')).toBe('בוטל')
    expect(kindLabel('postpone_cancelled')).toBe('בקשת דחייה בוטלה')
    expect(kindLabel('makeup_auto_moved')).toBe('יום ההשלמה השתנה')
    expect(kindLabel('something_else')).toBe('עדכון')
  })

  it('קישור לאירוע קיים רק כשהוא מצביע על אירוע', () => {
    expect(hasEventLink(n({}))).toBe(true)
    expect(hasEventLink(n({ link: '/me' }))).toBe(false)
    expect(hasEventLink(n({ link: null }))).toBe(false)
  })
})
