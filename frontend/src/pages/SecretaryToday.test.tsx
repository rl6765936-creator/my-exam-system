// @vitest-environment jsdom
// "מה מחכה לי היום" של המזכירות (M8, #167): שלושה חלקים, כל אחד עם מונה וקישור, ומסך ריק.
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { SecretaryTodayView, type TodayData } from './SecretaryToday'

afterEach(cleanup)

const item = (type: string, id: number, title: string, link: string, extra: object = {}) =>
  ({ type, id, title, subtitle: null, link, tag: null, due_at: null, ...extra })

const DATA: TodayData = {
  total: 4, empty: false,
  sections: [
    { key: 'lists', title: 'רשימות שמחכות להזנה', link: '/board', count: 2, items: [
      item('attendance', 1, 'להזין נוכחות: מבחן א', '/events/1?tab=attendance'),
      item('failed_list', 2, 'להזין רשימת מי שלא עברה: מבחן ב', '/events/2?tab=attendance', { tag: 'נשלחה תזכורת' }),
    ] },
    { key: 'makeup_days', title: 'ימי השלמה קרובים', link: '/makeup-sessions', count: 1, items: [
      item('makeup_day', 5, 'יום השלמה 21.12', '/slots/5', { subtitle: '3 נבחנות', tag: 'חסר טופס' }),
    ] },
    { key: 'overdue_requests', title: 'בקשות שלא נענו בזמן', link: '/approvals', count: 1, items: [
      item('overdue_approval', 9, 'מרים מבקשת להזיז: מבחן ג', '/approvals/9'),
    ] },
  ],
}

const view = (data: TodayData) => render(<MemoryRouter><SecretaryTodayView data={data} /></MemoryRouter>)

describe('מה מחכה לי היום', () => {
  it('מציג שלושה כרטיסים ושלוש לשוניות עם מונה, וקישור לרשימה המלאה', () => {
    view(DATA)
    const tabs = screen.getAllByRole('tab')
    expect(tabs.map((x) => x.textContent)).toEqual(['רשימות שמחכות להזנה2', 'ימי השלמה קרובים1', 'בקשות שלא נענו בזמן1'])
    expect(screen.getByTestId('hcard-lists').querySelector('a')?.getAttribute('href')).toBe('/board')
    expect(screen.getByTestId('hcard-overdue_requests').querySelector('a')?.getAttribute('href')).toBe('/approvals')
  })

  it('לשונית פעילה מציגה את הפריטים שלה עם תגית וכפתור פתיחה, ומחליפים בין לשוניות', () => {
    view(DATA)
    expect(screen.getByText('להזין נוכחות: מבחן א')).toBeTruthy()
    expect(screen.getByText('נשלחה תזכורת')).toBeTruthy()
    expect(screen.getAllByText('פתיחה').length).toBe(2)
    fireEvent.click(screen.getByRole('tab', { name: /ימי השלמה קרובים/ }))
    expect(screen.getByText('יום השלמה 21.12')).toBeTruthy()
    expect(screen.getByText('3 נבחנות')).toBeTruthy()
    expect(screen.getByText('חסר טופס')).toBeTruthy()
    expect(screen.queryByText('להזין נוכחות: מבחן א')).toBeNull()
  })

  it('חלק בלי פריטים מציג 0 ולא תוכן', () => {
    const d = { ...DATA, sections: DATA.sections.map((s) => s.key === 'makeup_days' ? { ...s, count: 0, items: [] } : s) }
    view(d)
    expect(screen.getByTestId('hcard-makeup_days').textContent).toContain('0')
    fireEvent.click(screen.getByRole('tab', { name: /ימי השלמה קרובים/ }))
    expect(screen.getByText(T.secretaryToday.nothing, { selector: '.st-panel-empty' })).toBeTruthy()
  })

  it('לא מציג יותר מ-8 פריטים בעמוד, ומעמד לעמוד הבא', () => {
    const many = Array.from({ length: 11 }, (_, k) => item('attendance', k + 1, `משימה ${k + 1}`, `/events/${k + 1}`))
    view({ total: 11, empty: false, sections: [{ key: 'lists', title: 'רשימות', link: '/board', count: 11, items: many }] })
    expect(screen.getAllByText('פתיחה').length).toBe(8)
    fireEvent.click(screen.getByRole('button', { name: 'עמוד 2' }))
    expect(screen.getAllByText('פתיחה').length).toBe(3)
  })

  it('מסך ריק מציג "אין משימות להיום"', () => {
    const d: TodayData = { total: 0, empty: true, sections: DATA.sections.map((s) => ({ ...s, count: 0, items: [] })) }
    view(d)
    expect(screen.getByText('אין משימות להיום')).toBeTruthy()
  })
})

describe('מה מחכה לי היום: המרכזות שלי (U5, #412)', () => {
  const MIXED: TodayData = {
    total: 2, empty: false, mine_total: 1, only_mine: false,
    sections: [{ key: 'lists', title: 'רשימות שמחכות להזנה', link: '/board', count: 2, items: [
      item('attendance', 1, 'להזין נוכחות: מבחן שלי', '/events/1', { mine: true, for_name: 'מרים דהן' }),
      item('attendance', 2, 'להזין נוכחות: מבחן של אחרת', '/events/2', { mine: false, for_name: 'פסי קינסטלכר' }),
    ] }],
  }

  it('מסמן פריט של מרכזת אחרת, ומציג את שם המרכזת', () => {
    const { container } = view(MIXED)
    const lis = Array.from(container.querySelectorAll('[data-mine]'))
    expect(lis.map((l) => l.getAttribute('data-mine'))).toEqual(['yes', 'no'])
    expect(within(lis[1] as HTMLElement).getByText(T.secretaryToday.notMine)).toBeTruthy()
    expect(within(lis[0] as HTMLElement).queryByText(T.secretaryToday.notMine)).toBeNull()
    expect(screen.getByText(T.secretaryToday.mineCount(1))).toBeTruthy()
    expect(screen.getByText(/פסי קינסטלכר/)).toBeTruthy()
  })

  it('המתג "רק שלי" מדווח על הבחירה', () => {
    const onFilter = vi.fn()
    render(<MemoryRouter><SecretaryTodayView data={MIXED} onlyMine={false} onFilter={onFilter} /></MemoryRouter>)
    fireEvent.click(screen.getByRole('button', { name: T.secretaryToday.onlyMine }))
    expect(onFilter).toHaveBeenCalledWith(true)
  })
})
