// @vitest-environment jsdom
// הדפסת הלוח (S3 #169, [096]): כותרת הדפסה, מילת הסוג, גיליון CSS, והודעת "כלום עוד לא סופי".
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import printCss from '../../print.css?raw'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { BoardItem } from './board'
import { StudentCalendar } from './StudentBoard'

afterEach(() => { cleanup(); vi.useRealTimers() })

const YEAR = { start: '2026-09-01', end: '2027-08-31' }
const TODAY = '2027-01-14'
const TABS = [{ key: 'all', label: 'הכול' }, { key: 'home_class-1', label: 'כיתה 1' }]
const STUDENT = { name: 'אסתי כהן', home_class: 'כיתה 1', specializations: ['חינוך מיוחד', 'אנגלית'] }
const ev = (over: Partial<BoardItem>): BoardItem => ({
  id: 1, kind: 'event', type: 'internal_exam', type_label: 'מבחן פנימי', title: 'מבחן בתנ"ך', date: TODAY, time: '09:00',
  group: 'כיתה 1', group_type: 'home_class', group_id: 1, tab: 'home_class-1', is_new: false, moved: false, pending: false, ...over,
})
const ITEMS = [ev({}), ev({ id: 2, title: 'הגשת עבודה', type: 'submission', type_label: 'הגשה', date: '2027-01-15' })]

const renderCal = (view?: 'month') => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(2027, 0, 14, 10))
  render(<StudentCalendar items={ITEMS} tabs={TABS} year={YEAR} today={TODAY} student={STUDENT} onOpen={() => {}} />)
  if (view) fireEvent.click(screen.getByRole('tab', { name: 'חודש' }))
}

describe('כותרת הדפסה', () => {
  it('מציגה שם, כיתת אם, התמחויות, תקופה ותאריך הדפסה', () => {
    renderCal()
    const h = screen.getByTestId('print-header')
    expect(h.className).toContain('print-only')
    const t = h.textContent!
    expect(t).toContain('אסתי כהן')
    expect(t).toContain('כיתה 1')
    expect(t).toContain('חינוך מיוחד, אנגלית')
    expect(t).toContain('ב׳–ח׳ שבט 10–16 בינואר 2027')
    expect(t).toContain('הודפס ב-ו׳ שבט תשפ״ז (14.1.27)')
  })

  it('בחודש התקופה היא החודש, ובלשונית – שם הלשונית', () => {
    renderCal('month')
    fireEvent.click(screen.getByRole('button', { name: /^הצגה:/ }))
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'כיתה 1' }))
    const t = screen.getByTestId('print-header').textContent!
    expect(t).toContain('שבט תשפ״ז ינואר 2027 – פברואר 2027')
    expect(t).toContain('כיתה 1')
  })

  it('כל פריט כולל מילת הסוג להדפסה (קריא בשחור-לבן)', () => {
    renderCal()
    const cell = screen.getByTestId('week').querySelector('[data-date="2027-01-14"]') as HTMLElement
    const w = within(cell).getByText(/מבחן פנימי/)
    expect(w.className).toContain('print-only')
  })
})

describe('הודעה שכלום עוד לא סופי', () => {
  it('מופיעה בצד הלוח, ומודפסת איתו', () => {
    renderCal()
    const n = screen.getByTestId('not-final')
    expect(n.textContent).toContain('הלוח עוד בתנועה')
    expect(n.className).not.toContain('no-print')
  })
})

describe('גיליון CSS להדפסה', () => {
  const css = printCss
  it('נפרד, עם @media print, מסתיר ניווט ומציג את אזור ההדפסה', () => {
    expect(css).toContain('@media print')
    expect(css).toContain('.print-only')
    expect(css).toContain('.no-print')
  })
})
