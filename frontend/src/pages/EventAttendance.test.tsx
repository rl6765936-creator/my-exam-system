// @vitest-environment jsdom
// לשונית "נוכחות ותוצאות" בדף המבחן (Issue #144): סינון "טרם הוזן", תיקון ידני, אישור רשימה עם המונים.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { EventAttendance, type ResultsView } from './EventAttendance'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

const row = (id: number, name: string, status: string, label: string) => ({
  id, student_id: 100 + id, name, national_id: '123456782', status, status_label: label, source: 'import', score: null,
})

const VIEW: ResultsView = {
  event_id: 7, list_status: 'pending', can_approve: true, approver: 'מרים', approved_by: null, approved_at: null,
  store_score: false,
  counts: { not_entered: 1, present: 0, absent: 1, passed: 1, failed: 1, postponed: 0 },
  rows: [row(1, 'אסתי', 'passed', 'עברה'), row(2, 'בתיה', 'absent', 'נעדרה'), row(3, 'גילה', 'failed', 'לא עברה'),
    row(4, 'דינה', 'not_entered', 'טרם הוזן')],
}

const calls = (m: ReturnType<typeof vi.fn>) =>
  m.mock.calls.map((c) => [String(c[0]).replace(/^.*\/api/, ''), c[1]?.method ?? 'GET', c[1]?.body ?? null])

function renderTab(view: ResultsView, after: unknown = { ok: true }) {
  const fetchMock = vi.fn((url: string, init?: RequestInit) =>
    Promise.resolve(json(String(url).endsWith('/results') && (init?.method ?? 'GET') === 'GET' ? view : after)))
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><EventAttendance eventId={7} /></ToastProvider></QueryClientProvider>)
  return fetchMock
}

describe('נוכחות ותוצאות במבחן', () => {
  it('מציג כל משתתפת עם הסטטוס, ת"ז מוסתרת', async () => {
    renderTab(VIEW)
    expect(await screen.findByText('אסתי')).toBeTruthy()
    expect(screen.getAllByText('*****6782')).toHaveLength(4)
    expect(screen.queryByText('123456782')).toBeNull()
  })

  it('סינון "טרם הוזן" משאיר רק את מי שעוד לא הוזנה', async () => {
    renderTab(VIEW)
    await screen.findByText('אסתי')
    fireEvent.click(screen.getByRole('checkbox'))
    expect(screen.queryByText('אסתי')).toBeNull()
    expect(screen.getByText('דינה')).toBeTruthy()
  })

  it('תיקון ידני שולח PATCH לשורה', async () => {
    const fetchMock = renderTab(VIEW)
    await screen.findByText('אסתי')
    fireEvent.change(screen.getByLabelText(`${T.attendance.cols.edit}: דינה`), { target: { value: 'absent' } })
    await waitFor(() => expect(calls(fetchMock)).toContainEqual(['/results/4', 'PATCH', JSON.stringify({ status: 'absent' })]))
  })

  it('כפתור האישור מראה כמה נעדרו וכמה לא עברו, ואישור שולח approve', async () => {
    const fetchMock = renderTab(VIEW)
    const btn = await screen.findByRole('button', { name: `${T.attendance.approve} (1 נעדרו · 1 לא עברו)` })
    fireEvent.click(btn)
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText(T.attendance.approveNotEntered(1))).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('button', { name: T.attendance.approveConfirm }))
    await waitFor(() => expect(calls(fetchMock)).toContainEqual(['/events/7/results/approve', 'POST', expect.anything()]))
  })

  it('מי שאינה מרכזת המקצוע לא רואה כפתור אישור', async () => {
    renderTab({ ...VIEW, can_approve: false })
    await screen.findByText('אסתי')
    expect(screen.queryByRole('button', { name: new RegExp(T.attendance.approve) })).toBeNull()
    expect(screen.getByText(T.attendance.waitingFor('מרים'))).toBeTruthy()
  })
})
