import { describe, expect, it } from 'vitest'
import { CHAIN_WAIT_NOTE, chainForecast, kodeshNote, type ChainOption } from './chain'

const base: ChainOption = {
  steps: [], kodesh_makeups: [], exams: 3, coordinators: ['מרים', 'חנה', 'אסתר'], approvers: ['חנה', 'אסתר'], students: 14,
}

describe('שרשרת החלפות (C2): טקסטי התחזית', () => {
  it('התחזית: מבחנים, תלמידות ומי מאשרת', () => {
    expect(chainForecast(base)).toBe('3 מבחנים · 14 תלמידות · מאשרות: חנה, אסתר')
  })

  it('מבחן אחד ותלמידה אחת בלשון יחיד, ובלי מאשרות', () => {
    expect(chainForecast({ ...base, exams: 1, students: 1, approvers: [] }))
      .toBe('מבחן אחד · תלמידה אחת · אין מרכזת נוספת שצריכה לאשר')
  })

  it('מבחן קודש לא זז: התלמידות עוברות להשלמה, ואם השעות מאפשרות אפשר לחזור', () => {
    const k = { event_id: 1, title: 'השקפה', date: '2027-03-04', coordinator: 'פסי', students: 5, can_return: false }
    const short = (iso: string) => `יום ${iso.slice(8)}`
    expect(kodeshNote(k, short)).toBe('5 תלמידות עם השקפה ב-יום 04 יעברו להשלמה של מבחן הקודש (מבחן קודש לא זז).')
    expect(kodeshNote({ ...k, can_return: true, students: 1 }, short)).toContain('לבחור לחזור ליום המקורי')
  })

  it('שום דבר לא זז לפני שכולן מאשרות', () => {
    expect(CHAIN_WAIT_NOTE).toContain('שום דבר לא זז')
    expect(CHAIN_WAIT_NOTE).toContain('מסרבת')
  })
})
