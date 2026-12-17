// סטטוסי אירוע (אפיון טכנולוגי §4.3, UML §10.1) – משימה 017.
import { describe, expect, it } from 'vitest'
import { EVENT_STATUSES, canDeleteEvent, eventStatusTag, savedEventMessage } from './eventStatus'

describe('סטטוסי אירוע', () => {
  it('ששת הסטטוסים של פרק 10, בשמות של השרת', () => {
    expect([...EVENT_STATUSES].sort()).toEqual(['cancelled', 'draft', 'expired', 'pending_approval', 'published', 'rejected'])
  })

  it('צבע התגית לפי הסטטוס', () => {
    expect(eventStatusTag('published')).toBe('tag ok')
    expect(eventStatusTag('pending_approval')).toBe('tag mark')
    expect(eventStatusTag('draft')).toBe('tag dashed')
    expect(eventStatusTag('rejected')).toBe('tag bad')
    expect(eventStatusTag('cancelled')).toBe('tag bad')
  })

  it('מחיקה רק לפני פרסום', () => {
    expect(canDeleteEvent('draft')).toBe(true)
    expect(canDeleteEvent('pending_approval')).toBe(true)
    expect(canDeleteEvent('published')).toBe(false)
    expect(canDeleteEvent('cancelled')).toBe(false)
  })

  it('הודעה אחרי שמירה', () => {
    expect(savedEventMessage('published')).toBe('האירוע פורסם')
    expect(savedEventMessage('pending_approval')).toBe('נשלחה בקשת אישור. האירוע ממתין')
    expect(savedEventMessage('draft')).toBe('נשמר כמועד לא סופי')
  })
})
