// לוח עומס צבוע (E3 #150): הכתובת לשרת, צבע ותיאור לכל יום.
import { describe, expect, it } from 'vitest'
import { dayClass, dayTitle, hasParticipants, leadingBlanks, loadMapUrl, monthOf, shiftMonth, type LoadDay } from './loadMap'

const day = (over: Partial<LoadDay> = {}): LoadDay => ({
  date: '2027-03-15', school_day: true, holiday: null, score: 0, level: 0, events: 0, expected: null, ...over,
})

describe('loadMapUrl', () => {
  it('קבוצה מהטופס עם הוצאות, הוספות, סוג וימים חסומים', () => {
    const u = loadMapUrl('2027-03', { group: 'specialization:3', exclude: [4, 5], add: [9], type: 'internal_exam', blockedBefore: 2, blockedAfter: '' })
    const q = new URLSearchParams(u.split('?')[1])
    expect(u.startsWith('/conflicts/load-map?')).toBe(true)
    expect(q.get('month')).toBe('2027-03')
    expect(q.get('group_type')).toBe('specialization')
    expect(q.get('group_id')).toBe('3')
    expect(q.getAll('exclude_ids')).toEqual(['4', '5'])
    expect(q.getAll('add_ids')).toEqual(['9'])
    expect(q.get('type')).toBe('internal_exam')
    expect(q.get('blocked_before')).toBe('2')
    expect(q.has('blocked_after')).toBe(false)
  })

  it('כל המוסד: בלי group_id', () => {
    const q = new URLSearchParams(loadMapUrl('2027-03', { group: 'institution:' }).split('?')[1])
    expect(q.get('group_type')).toBe('institution')
    expect(q.has('group_id')).toBe(false)
  })

  it('אירוע קיים (שינוי תאריך): רק event_id', () => {
    const q = new URLSearchParams(loadMapUrl('2027-03', { eventId: 7, group: 'specialization:3' }).split('?')[1])
    expect(q.get('event_id')).toBe('7')
    expect(q.has('group_type')).toBe(false)
  })

  it('בלי קבוצה ובלי אירוע אין משתתפות', () => {
    expect(hasParticipants({})).toBe(false)
    expect(hasParticipants({ group: '' })).toBe(false)
    expect(hasParticipants({ eventId: 3 })).toBe(true)
  })
})

describe('חודשים', () => {
  it('מעבר חודש, גם בין שנים', () => {
    expect(monthOf('2026-12-18')).toBe('2026-12')
    expect(shiftMonth('2026-12', 1)).toBe('2027-01')
    expect(shiftMonth('2027-01', -1)).toBe('2026-12')
  })
  it('תאים ריקים לפני היום הראשון (השבוע מתחיל בראשון)', () => {
    expect(leadingBlanks('2027-08')).toBe(0) // 1.8.2027 יום ראשון
    expect(leadingBlanks('2027-03')).toBe(1) // 1.3.2027 יום שני
  })
})

describe('צבע ותיאור ליום', () => {
  it('צבע לפי רמת העומס, ונבחר', () => {
    expect(dayClass(day({ level: 2 }), '')).toBe('l2')
    expect(dayClass(day({ level: 3 }), '2027-03-15')).toBe('l3 sel')
  })
  it('שבת וחג מסומנים ולא צבועים', () => {
    const sat = day({ school_day: false, holiday: 'שבת', expected: null })
    expect(dayClass(sat, '')).toBe('off')
    expect(dayTitle(sat)).toContain('שבת')
    expect(dayTitle(day({ school_day: false, holiday: 'חופשת פסח' }))).toContain('חופשת פסח')
  })
  it('התנגשות צפויה מסומנת ומתוארת', () => {
    const d = day({ level: 1, events: 2, expected: 'clash' })
    expect(dayClass(d, '')).toBe('l1 x-clash')
    expect(dayTitle(d)).toContain('התנגשות')
    expect(dayTitle(d)).toContain('2 אירועים')
    expect(dayTitle(day({ expected: 'load' }))).toContain('עומס')
  })
})

describe('loadMapUrl – שעה ומשך (U3)', () => {
  it('שולח שעה ומשך רק כששניהם ידועים', () => {
    const u = new URLSearchParams(loadMapUrl('2027-03', { group: 'specialization:3', type: 'internal_exam', time: '10:00', durationMinutes: 90 }).split('?')[1])
    expect(u.get('time')).toBe('10:00')
    expect(u.get('duration_minutes')).toBe('90')
    const v = new URLSearchParams(loadMapUrl('2027-03', { group: 'specialization:3', type: 'internal_exam', time: '10:00', durationMinutes: null }).split('?')[1])
    expect(v.has('time')).toBe(false)
  })
})
