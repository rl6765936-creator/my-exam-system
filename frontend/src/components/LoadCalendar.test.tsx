// @vitest-environment jsdom
// לוח עומס צבוע ותצוגת ההתנגשות (E3 #150): רכיבים לשימוש חוזר ביצירה ובשינוי תאריך.
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import LoadCalendar from './LoadCalendar'
import { Alternatives, CheckStatus, ClashPanel, FindingList, type Analysis } from './ClashPanel'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const MAP = {
  month: '2027-03', students: 11,
  days: [
    { date: '2027-03-12', school_day: true, holiday: null, score: 0, level: 0, events: 0, expected: null },
    { date: '2027-03-13', school_day: false, holiday: 'שבת', score: 0, level: 0, events: 0, expected: null },
    { date: '2027-03-14', school_day: true, holiday: null, score: 22, level: 2, events: 1, expected: 'clash' },
    { date: '2027-03-15', school_day: true, holiday: null, score: 40, level: 3, events: 2, expected: 'load' },
  ],
}

function stubFetch(body: unknown) {
  const f = vi.fn().mockImplementation(async () => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } }))
  vi.stubGlobal('fetch', f)
  return f
}

describe('LoadCalendar', () => {
  it('בלי קבוצה – הסבר, בלי פנייה לשרת', () => {
    const f = stubFetch(MAP)
    render(<LoadCalendar query={{ group: '' }} value="" onPick={() => {}} />)
    expect(screen.getByText('בחרי קבוצה', { exact: false })).toBeTruthy()
    expect(f).not.toHaveBeenCalled()
  })

  it('צובע לפי עומס, מסמן שבת והתנגשות צפויה, ומציג מקרא', async () => {
    const f = stubFetch(MAP)
    const pick = vi.fn()
    render(<LoadCalendar query={{ group: 'specialization:3', type: 'internal_exam' }} value="2027-03-15" onPick={pick} />)
    const clash = await screen.findByRole('button', { name: /\(14\) –/ })
    expect(String(f.mock.calls[0][0])).toContain('/conflicts/load-map?month=2027-03')
    expect(clash.className).toBe('l2 x-clash')
    const sat = screen.getByRole('button', { name: /\(13\) –/ }) as HTMLButtonElement
    expect(sat.disabled).toBe(true)
    expect(sat.title).toContain('שבת')
    expect(screen.getByRole('button', { name: /\(15\) –/ }).className).toBe('l3 x-load sel')
    for (const t of ['פנוי', 'קל', 'בינוני', 'כבד', 'שבת, חג או חופשה', 'התנגשות צפויה']) {
      expect(screen.getByText(t, { exact: false })).toBeTruthy()
    }
    fireEvent.click(screen.getByRole('button', { name: /\(12\) –/ }))
    expect(pick).toHaveBeenCalledWith('2027-03-12')
  })

  it('אירוע קיים: מבקש לפי event_id, ומדפדף בין חודשים', async () => {
    const f = stubFetch(MAP)
    render(<LoadCalendar query={{ eventId: 7 }} value="2027-03-15" onPick={() => {}} />)
    await screen.findByRole('button', { name: /\(14\) –/ })
    expect(String(f.mock.calls[0][0])).toContain('event_id=7')
    fireEvent.click(screen.getByRole('button', { name: 'החודש הבא' }))
    await vi.waitFor(() => expect(String(f.mock.calls.at(-1)![0])).toContain('month=2027-04'))
  })
})

const CLASH: Analysis = {
  status: 'clash', has_clash: true, load_only: false, needs_approval_from: ['חנה וולף'], approver_ids: [3],
  alternatives: [{ date: '2027-03-17', level: 0, load: 0 }, { date: '2027-03-18', level: 1, load: 2 }], no_alternative: false,
  findings: [
    { kind: 'clash', subkind: 'same_day', subkind_label: 'מבחן נוסף באותו יום', event_id: 1, title: 'מבני נתונים', date: '2027-03-14', group: 'מחשבים', count: 4, my_student_names: ['חיה לוי'], approver_name: 'חנה וולף', own_event: false },
    { kind: 'load', subkind: 'load_event', subkind_label: 'עומס', event_id: 2, title: 'טיול', date: '2027-03-14', group: 'מחשבים', count: 2, my_student_names: [], approver_name: null },
  ],
}

describe('תצוגת ההתנגשות', () => {
  it('פרטים: אירוע, קבוצה, כמה תלמידות, שמות התלמידות שלה ומי מאשרת', () => {
    render(<FindingList findings={CLASH.findings} />)
    expect(screen.getByText('מבחן נוסף באותו יום: מבני נתונים')).toBeTruthy()
    expect(screen.getByText('מאשרת: חנה וולף', { exact: false })).toBeTruthy()
    expect(screen.getByText('מהתלמידות שלך: חיה לוי')).toBeTruthy()
    expect(screen.getAllByTestId('finding')).toHaveLength(2)
  })

  it('התנגשות עם אירוע שלה: מאשרת במקום', () => {
    render(<FindingList findings={[{ ...CLASH.findings[0], own_event: true, approver_name: 'מרים דהן' }]} />)
    expect(screen.getByText('אירוע של מרים דהן עצמה', { exact: false })).toBeTruthy()
  })

  it('בחירת חלופה ממלאת את התאריך', () => {
    const pick = vi.fn()
    render(<Alternatives a={CLASH} onPick={pick} />)
    fireEvent.click(screen.getAllByRole('button')[0])
    expect(pick).toHaveBeenCalledWith('2027-03-17')
  })

  it('אין חלופה: "אין תאריך פנוי בטווח"', () => {
    render(<Alternatives a={{ ...CLASH, alternatives: [], no_alternative: true }} onPick={() => {}} />)
    expect(screen.getByText('אין תאריך פנוי בטווח')).toBeTruthy()
  })

  it('עומס בלבד: "לפרסם בכל זאת"; התנגשות: בקשת אישור (נקודת החיבור ל-E4)', () => {
    const confirm = vi.fn(), send = vi.fn()
    const props = { urgent: false, setUrgent: () => {}, busy: false, onSend: send, onConfirmLoad: confirm, onBack: () => {} }
    const { unmount } = render(<ClashPanel a={{ ...CLASH, has_clash: false, load_only: true, status: 'load', findings: [CLASH.findings[1]] }} {...props} />)
    fireEvent.click(screen.getByRole('button', { name: 'לפרסם בכל זאת' }))
    expect(confirm).toHaveBeenCalled()
    unmount()
    render(<ClashPanel a={CLASH} {...props} />)
    fireEvent.click(screen.getByRole('button', { name: 'שליחת בקשת אישור לחנה וולף' }))
    expect(send).toHaveBeenCalled()
  })

  it('שורת המצב לפי הבדיקה', () => {
    const { rerender } = render(<CheckStatus a={null} checking />)
    expect(screen.getByText('בודקת מול הלוח…')).toBeTruthy()
    rerender(<CheckStatus a={{ ...CLASH, status: 'free', has_clash: false, findings: [] }} checking={false} />)
    expect(screen.getByText('אין התנגשות', { exact: false })).toBeTruthy()
    rerender(<CheckStatus a={CLASH} checking={false} />)
    expect(screen.getByTestId('check-status').className).toContain('bad')
  })
})
