// @vitest-environment jsdom
// U9 (#448): שיבוץ כל החובות הנבחרות ליום השלמה אחד (מזכירות), עם סיכום וסיבה לכל חובה שלא שובצה.
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import Debts from './Debts'

const auth = vi.hoisted(() => ({ current: { me: { id: 9, subjects: [] }, has: (...r: string[]) => r.includes('secretary') } as any }))
vi.mock('../auth', () => ({ useAuth: () => auth.current }))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const duty = (id: number, student: string, over: Record<string, unknown> = {}) => ({
  id, student_id: id, student, national_id: '123456782', home_class: 'יב1', student_status: 'active', event: `מבחן ${id}`,
  event_date: '2026-12-01', subject: 'תנ"ך', reason: 'absent', reason_label: 'נעדרה', status: 'open', status_label: 'פתוחה',
  close_reason: null, can_close: false, requests: [], active_request: null, ...over,
})
const ROWS = [
  duty(1, 'רחל לוי'), duty(2, 'שרה כהן'),
  duty(3, 'לאה גולד', { status: 'in_progress', active_request: { id: 30, status: 'placed', status_label: 'שובצה', attempt: 1, slot: null } }),
]

function setup(post: unknown) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') return json(post)
    const u = String(url)
    if (u.includes('/basedata')) return json({ subjects: [] })
    if (u.includes('/makeup-sessions')) return json([{ id: 7, date: '2027-01-05', time: '14:30', subjects: [{ id: 1, name: 'תנ"ך' }], events: [] }])
    if (u.includes('/makeup-requests/duties/')) return json({ slots: [], reasons: ['מחלה'], other_reason: 'אחר' })
    return json(ROWS)
  })
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><MemoryRouter><ToastProvider><Debts /></ToastProvider></MemoryRouter></QueryClientProvider>)
  return fetchMock
}

describe('שיבוץ החובות הנבחרות', () => {
  it('רק חובות שאפשר לשבץ נבחרות; שולח יום וסיבה ומציג למה לא שובצה', async () => {
    const fetchMock = setup({ done: 1, failed: 1, results: [{ id: 1, ok: true, reason: null, result: 'pending' },
      { id: 2, ok: false, reason: 'ביום הזה כבר יש לך 2 מבחני השלמה' }] })
    await screen.findByText('רחל לוי')
    expect(screen.queryByLabelText(T.bulk.select('לאה גולד'))).toBeNull()  // כבר יש לה בקשה פעילה
    fireEvent.click(screen.getByLabelText(T.bulk.selectAll))
    expect(screen.getByText(T.bulk.selected(2))).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: T.bulk.assign }))
    await screen.findByRole('option', { name: 'מחלה' })
    await screen.findByRole('option', { name: /14:30/ })
    fireEvent.change(screen.getByLabelText(T.bulk.day), { target: { value: '7' } })
    fireEvent.change(screen.getByLabelText(T.bulk.reason), { target: { value: 'מחלה' } })
    fireEvent.click(screen.getByRole('button', { name: T.bulk.assignSend }))
    expect(await screen.findByText(T.bulk.assigned(1, 1))).toBeTruthy()
    expect(screen.getByText(/כבר יש לך 2 מבחני השלמה/)).toBeTruthy()
    const call = fetchMock.mock.calls.find((c) => c[1]?.method === 'POST')!
    expect(String(call[0])).toContain('/duties/bulk-assign')
    expect(JSON.parse(String(call[1]?.body))).toEqual({ slot_id: 7, reason: 'מחלה', reason_text: null, ids: [1, 2] })
  })

  it('מרכזת לא רואה תיבות בחירה (השיבוץ רק למזכירות)', async () => {
    auth.current = { me: { id: 5, subjects: [] }, has: (...r: string[]) => r.includes('coordinator') }
    setup({})
    await screen.findByText('רחל לוי')
    expect(screen.queryByLabelText(T.bulk.selectAll)).toBeNull()
  })
})
