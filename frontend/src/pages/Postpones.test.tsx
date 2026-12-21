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
  { id: 3, student: 'לאה גולד', event: 'מבחן ג', event_id: 12, event_date: '2027-01-12', reason: 'אירוע משפחתי', reason_text: null, status: 'rejected', status_label: 'נדחתה', decision_note: 'אין צורך', urgent: false, by_secretary: false,
    details: { kind: 'family_event', simcha_type: 'wedding', date: '2027-01-12', kinship: 1 }, note: 'צריכה לנסוע מראש' },
]

function setup() {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => (init?.method === 'POST' ? json({ ok: true }) : json(ROWS)))
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><MemoryRouter><ToastProvider><Postpones /></ToastProvider></MemoryRouter></QueryClientProvider>)
  return fetchMock
}

describe('בקשות דחייה אצל המרכזת', () => {
  it('מסמן דחופה ו"לא טופלה", ופעולות רק בממתינה', async () => {
    setup()
    expect(await screen.findByText('רחל לוי')).toBeTruthy()
    expect(screen.getByText(X.urgent)).toBeTruthy()
    expect(screen.getByText('לא טופלה')).toBeTruthy()
    expect(screen.getAllByRole('button', { name: X.approve })).toHaveLength(1)
  })

  it('אישור שולח approve=true', async () => {
    const fetchMock = setup()
    fireEvent.click(await screen.findByRole('button', { name: X.approve }))
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => String(c[0]).endsWith('/postpone/1/decide'))).toBe(true))
    const call = fetchMock.mock.calls.find((c) => c[1]?.method === 'POST')!
    expect(JSON.parse(String(call[1]?.body))).toEqual({ approve: true })
  })

  it('דחייה דורשת נימוק ושולחת אותו', async () => {
    const fetchMock = setup()
    fireEvent.click(await screen.findByRole('button', { name: X.reject }))
    const send = screen.getAllByRole('button', { name: X.reject }).at(-1) as HTMLButtonElement
    expect(send.disabled).toBe(true)
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'אין אישור' } })
    fireEvent.click(send)
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => c[1]?.method === 'POST')).toBe(true))
    const call = fetchMock.mock.calls.find((c) => c[1]?.method === 'POST')!
    expect(JSON.parse(String(call[1]?.body))).toEqual({ approve: false, note: 'אין אישור' })
  })

  it('מציג למרכזת את פרטי השמחה, רמת הקרבה עם הדוגמאות וההערה', async () => {
    setup()
    expect(await screen.findByText('לאה גולד')).toBeTruthy()
    const txt = screen.getByTestId('pp-view').textContent ?? ''
    expect(txt).toContain(T.postponements.simchaTypes.wedding)
    expect(txt).toContain(T.postponements.kinship[1].name)
    expect(txt).toContain(T.postponements.kinship[1].examples)
    expect(txt).toContain('צריכה לנסוע מראש')
  })

  it('פעולה על הנבחרות: רק ממתינות נבחרות, דחייה עם נימוק אחד, וסיכום (U9)', async () => {
    const fetchMock = setup()
    fetchMock.mockImplementation(async (_url: string, init?: RequestInit) => (init?.method === 'POST'
      ? json({ done: 0, failed: 1, results: [{ id: 1, ok: false, reason: 'כבר טופלה' }] }) : json(ROWS)))
    await screen.findByText('רחל לוי')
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
    expect(JSON.parse(String(call[1]?.body))).toEqual({ approve: false, note: 'לא מוצדק', ids: [1] })
    expect(screen.getByText(/כבר טופלה/)).toBeTruthy()
  })
})

