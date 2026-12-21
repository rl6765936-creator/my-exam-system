// @vitest-environment jsdom
// בקשות דחייה אצל המרכזת (P1, #161): אישור, דחייה עם נימוק חובה, סימון דחופה ו"לא טופלה".
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import Postpones from './Postpones'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const X = T.postponements
const ROWS = [
  { id: 1, student: 'רחל לוי', event: 'מבחן א', event_id: 10, event_date: '2027-01-10', reason: 'מחלה', reason_text: null, status: 'pending', status_label: 'ממתינה', decision_note: null, urgent: true, by_secretary: false },
  { id: 2, student: 'שרה כהן', event: 'מבחן ב', event_id: 11, event_date: '2027-01-11', reason: 'אחר', reason_text: 'נסיעה', status: 'expired', status_label: 'לא טופלה', decision_note: null, urgent: false, by_secretary: true },
  { id: 3, student: 'לאה גולד', event: 'מבחן ג', event_id: 12, event_date: '2027-01-12', reason: 'אירוע משפחתי', reason_text: null, status: 'rejected', status_label: 'נדחתה', decision_note: 'אין צורך', urgent: false, by_secretary: false },
  { id: 4, student: 'דנה בר', event: 'מבחן ד', event_id: 13, event_date: '2027-01-13', reason: 'אירוע משפחתי', reason_text: null, status: 'pending', status_label: 'ממתינה', decision_note: null, urgent: false, by_secretary: false,
    details: { kind: 'family_event', simcha_type: 'wedding', date: '2027-01-12', kinship: 1 }, note: 'צריכה לנסוע מראש' },
]

function setup() {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => (init?.method === 'POST' ? json({ ok: true }) : json(ROWS)))
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><MemoryRouter><ToastProvider><Postpones /></ToastProvider></MemoryRouter></QueryClientProvider>)
  return fetchMock
}

const open = (name: string) => fireEvent.click(screen.getByTestId(name))

describe('בקשות דחייה אצל המרכזת (תיבה)', () => {
  it('הרשימה מציגה ממתינות, מסמנת דחופה, והראשונה נבחרת עם פעולות', async () => {
    setup()
    expect((await screen.findAllByText('רחל לוי')).length).toBeGreaterThan(0)
    expect(screen.getAllByText(X.urgent).length).toBeGreaterThan(0)
    expect(screen.getByTestId('pp-item-1').getAttribute('aria-current')).toBe('true')
    expect(screen.queryByTestId('pp-item-2')).toBeNull() // "לא טופלה" לא ברשימת הממתינות
    expect(screen.getAllByRole('button', { name: X.approveRequest })).toHaveLength(1)
  })

  it('סינון "טופלו" מציג לא טופלה ונדחתה, בלי כפתורי החלטה', async () => {
    setup()
    await screen.findAllByText('רחל לוי')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(X.filterDone) }))
    expect(screen.getAllByText('לא טופלה').length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: X.approveRequest })).toBeNull()
    open('pp-item-3')
    expect(screen.getByRole('heading', { name: 'לאה גולד' })).toBeTruthy()
    expect(screen.getByText('אין צורך')).toBeTruthy() // נימוק ההחלטה
  })

  it('אישור שולח approve=true, ועם הערה גם אותה', async () => {
    const fetchMock = setup()
    fireEvent.change(await screen.findByLabelText(X.studentNote), { target: { value: 'בהצלחה' } })
    fireEvent.click(screen.getByRole('button', { name: X.approveRequest }))
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => String(c[0]).endsWith('/postpone/1/decide'))).toBe(true))
    const call = fetchMock.mock.calls.find((c) => c[1]?.method === 'POST')!
    expect(JSON.parse(String(call[1]?.body))).toEqual({ approve: true, note: 'בהצלחה' })
  })

  it('אישור בלי הערה שולח approve=true בלבד', async () => {
    const fetchMock = setup()
    fireEvent.click(await screen.findByRole('button', { name: X.approveRequest }))
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => c[1]?.method === 'POST')).toBe(true))
    expect(JSON.parse(String(fetchMock.mock.calls.find((c) => c[1]?.method === 'POST')![1]?.body))).toEqual({ approve: true })
  })

  it('דחייה בלי נימוק לא נשלחת ומציגה הסבר, ועם נימוק נשלחת', async () => {
    const fetchMock = setup()
    fireEvent.click(await screen.findByRole('button', { name: X.reject }))
    expect(screen.getByRole('alert').textContent).toBe(X.rejectNeedsNote)
    expect(fetchMock.mock.calls.some((c) => c[1]?.method === 'POST')).toBe(false)
    fireEvent.change(screen.getByLabelText(X.studentNote), { target: { value: 'אין אישור' } })
    fireEvent.click(screen.getByRole('button', { name: X.reject }))
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => c[1]?.method === 'POST')).toBe(true))
    expect(JSON.parse(String(fetchMock.mock.calls.find((c) => c[1]?.method === 'POST')![1]?.body))).toEqual({ approve: false, note: 'אין אישור' })
  })

  it('"הבקשה הבאה" ובחירה ברשימה מחליפות את הפירוט', async () => {
    setup()
    await screen.findAllByText('רחל לוי')
    expect(screen.getByRole('heading', { name: 'רחל לוי' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: X.nextRequest }))
    expect(screen.getByRole('heading', { name: 'דנה בר' })).toBeTruthy()
    expect(screen.getByTestId('pp-item-4').getAttribute('aria-current')).toBe('true')
    open('pp-item-1')
    expect(screen.getByRole('heading', { name: 'רחל לוי' })).toBeTruthy()
  })

  it('מציג למרכזת את פרטי השמחה, רמת הקרבה עם הדוגמאות וההערה', async () => {
    setup()
    await screen.findAllByText('רחל לוי')
    open('pp-item-4')
    const txt = screen.getByTestId('pp-view').textContent ?? ''
    expect(txt).toContain(T.postponements.simchaTypes.wedding)
    expect(txt).toContain(T.postponements.kinship[1].name)
    expect(txt).toContain(T.postponements.kinship[1].examples)
    expect(screen.getByTestId('pp-note').textContent).toContain('צריכה לנסוע מראש')
  })

  it('בלי בקשות: מצב ריק', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json([])))
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><MemoryRouter><ToastProvider><Postpones /></ToastProvider></MemoryRouter></QueryClientProvider>)
    expect(await screen.findByText(X.emptyAllTitle)).toBeTruthy()
  })

  it('פעולה על הנבחרות: רק ממתינות נבחרות, דחייה עם נימוק אחד, וסיכום (U9)', async () => {
    const fetchMock = setup()
    fetchMock.mockImplementation(async (_url: string, init?: RequestInit) => (init?.method === 'POST'
      ? json({ done: 0, failed: 1, results: [{ id: 1, ok: false, reason: 'כבר טופלה' }] }) : json(ROWS)))
    await screen.findAllByText('רחל לוי')
    // רק לבקשה הממתינה יש תיבת בחירה
    expect(screen.getByLabelText(T.bulk.select('רחל לוי'))).toBeTruthy()
    expect(screen.queryByLabelText(T.bulk.select('שרה כהן'))).toBeNull()
    fireEvent.click(screen.getByLabelText(T.bulk.selectAll))
    fireEvent.click(screen.getByRole('button', { name: T.bulk.reject }))
    fireEvent.change(screen.getByLabelText(T.bulk.rejectReason), { target: { value: 'לא מוצדק' } })
    fireEvent.click(screen.getAllByRole('button', { name: T.bulk.rejectSend }).at(-1)!)
    expect(await screen.findByText(T.bulk.rejected(0, 1))).toBeTruthy()
    const call = fetchMock.mock.calls.find((c) => c[1]?.method === 'POST')!
    expect(String(call[0])).toContain('/postpone/bulk-decide')
    expect(JSON.parse(String(call[1]?.body))).toEqual({ approve: false, note: 'לא מוצדק', ids: [1, 4] })
    expect(screen.getByText(/כבר טופלה/)).toBeTruthy()
  })
})

