// מועדי השלמה (M2, #147): הסינון ברשימה ותצוגת ההשפעה לפני שינוי.
import { describe, expect, it } from 'vitest'
import { canAccess } from '../access'
import type { Me } from '../auth'
import { T } from '../texts'
import { impactLines, sessionsQuery, type Impact } from './Slots'

const who = (id: number) => ({ request_id: id, student: 'א', event: 'ב', status_label: 'שובצה' })
const none: Impact = { date_changed: true, targets_changed: false, notified: [], released: [], over_limit: [], pending_released: [] }

describe('רשימת מועדי השלמה', () => {
  it('בונה את הסינון לשרת רק מהשדות שמולאו', () => {
    expect(sessionsQuery({ status: 'upcoming', subject: '', from: '', to: '' })).toBe('/makeup-sessions?status=upcoming')
    expect(sessionsQuery({ status: 'all', subject: '4', from: '2027-01-01', to: '2027-01-31' }))
      .toBe('/makeup-sessions?status=all&subject_id=4&date_from=2027-01-01&date_to=2027-01-31')
  })

  it('פתוחה לכל הצוות ולא לתלמידה', () => {
    for (const r of ['coordinator', 'secretary', 'super_role']) {
      expect(canAccess({ roles: [r] } as unknown as Me, '/makeup-sessions')).toBe(true)
    }
    expect(canAccess({ roles: ['student'] } as unknown as Me, '/makeup-sessions')).toBe(false)
    expect(canAccess({ roles: ['student'] } as unknown as Me, '/slots/3')).toBe(false)
  })
})

describe('תצוגת ההשפעה לפני שינוי מועד', () => {
  it('מסכמת מי תקבל הודעה, מי תחזור לבחירת מועד ומי תעבור את המותר ביום', () => {
    expect(impactLines({ ...none, notified: [who(1), who(2)], released: [who(3)], over_limit: [who(1)] })).toEqual([
      T.sessions.impact.notified(2), T.sessions.impact.released(1), T.sessions.impact.overLimit(1),
    ])
  })

  it('מציגה גם בקשות ממתינות שיאבדו את היום (FIX50)', () => {
    expect(impactLines({ ...none, pending_released: [who(4)] })).toEqual([T.sessions.impact.pendingReleased(1)])
  })

  it('בלי נבחנות מושפעות', () => {
    expect(impactLines(none)).toEqual([T.sessions.impact.none])
  })
})

describe('מועדי השלמה בעיצוב "תיבה"', () => {
  it('הטקסטים של המסך נמצאים בבלוק staffMakeups', () => {
    expect(T.staffMakeups.slotsCols.waiting).toBeTruthy()
    expect(T.staffMakeups.eligTiles.waiting).toBeTruthy()
  })
})
