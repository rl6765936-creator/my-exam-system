// @vitest-environment jsdom
// "הבקשות שלי" (P1, #161): כל הסטטוסים, נימוק הדחייה, ביטול רק כשממתינה, הפניה להשלמה כשאושרה.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../../texts'
import { ToastProvider } from '../../ui'
import { StudentRequests, type MyRequest } from './StudentLists'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const X = T.postponements
const base = { event_date: '2027-01-10', reason: 'מחלה', by_secretary: false, can_cancel: false, makeup_link: null, decision_note: null }
const ROWS: MyRequest[] = [
  { ...base, id: 1, event: 'מבחן ממתין', status: 'pending', status_label: 'ממתינה', can_cancel: true },
  { ...base, id: 2, event: 'מבחן מאושר', status: 'approved', status_label: 'אושרה', makeup_link: '/me/makeups' },
  { ...base, id: 3, event: 'מבחן נדחה', status: 'rejected', status_label: 'נדחתה', decision_note: 'אין אישור רפואי' },
  { ...base, id: 4, event: 'מבחן בוטל', status: 'cancelled', status_label: 'בוטלה' },
  { ...base, id: 5, event: 'מבחן שלא טופל', status: 'expired', status_label: 'לא טופלה' },
  { ...base, id: 6, event: 'מבחן עם פרטים', status: 'pending', status_label: 'בטיפול', details: { kind: 'illness', from: '2027-01-05' }, note: 'הערה למרכזת' },
]

function setup(rows: MyRequest[]) {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => (init?.method === 'POST' ? json({ ok: true }) : json(rows)))
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><MemoryRouter><ToastProvider><StudentRequests /></ToastProvider></MemoryRouter></QueryClientProvider>)
  return fetchMock
}

describe('הבקשות שלי', () => {
  it('מציג את כל הסטטוסים עם הנימוק וההפניה להשלמה', async () => {
    setup(ROWS)
    expect(await screen.findByText('מבחן ממתין')).toBeTruthy()
    for (const l of ['ממתינה', 'אושרה', 'נדחתה', 'בוטלה', 'לא טופלה']) expect(screen.getByText(l)).toBeTruthy()
    expect(screen.getByText('אין אישור רפואי')).toBeTruthy()
    expect(screen.getByRole('link', { name: X.toMakeup }).getAttribute('href')).toBe('/me/makeups')
  })

  it('ביטול רק בבקשה שממתינה', async () => {
    const fetchMock = setup(ROWS)
    await screen.findByText('מבחן ממתין')
    const buttons = screen.getAllByRole('button', { name: X.cancelRequest })
    expect(buttons).toHaveLength(1)
    fireEvent.click(buttons[0])
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => String(c[0]).endsWith('/me/postpone/1/cancel'))).toBe(true))
  })

  it('מציג את הפרטים וההערה, ובקשה ישנה בלי פרטים לא מציגה כלום', async () => {
    setup(ROWS)
    await screen.findByText('מבחן עם פרטים')
    expect(screen.getAllByTestId('pp-view')).toHaveLength(1)
    expect(screen.getByTestId('pp-view').textContent).toContain('הערה למרכזת')
  })

  it('בלי בקשות: הודעה ריקה', async () => {
    setup([])
    expect(await screen.findByText(X.mineEmpty)).toBeTruthy()
  })
})
