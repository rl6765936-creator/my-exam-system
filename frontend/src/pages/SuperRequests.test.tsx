// @vitest-environment jsdom
// אישור במקום מרכזת (R1 #201): כפתור רק כשמותר, וסיבה חובה לפני השליחה.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import SuperRequests, { type SuperRequest } from './SuperRequests'

const row = (o: Partial<SuperRequest>): SuperRequest => ({
  type: 'approval', id: 1, title: 'מבחן בתכנות', subtitle: 'חנה', urgent: false, late: false, can_decide: false,
  coordinators: ['מרים לוי'], link: null, ...o,
})
const json = (d: unknown) => new Response(JSON.stringify(d), { status: 200, headers: { 'Content-Type': 'application/json' } })
const fetchMock = vi.fn()

beforeEach(() => {
  fetchMock.mockReset()
  fetchMock.mockImplementation(async (_u: string, init?: RequestInit) => init?.method === 'POST' ? json({ ok: true, status: 'approved', reason: null })
    : json([row({ id: 1, title: 'רגילה' }), row({ id: 2, type: 'postpone', title: 'דחופה מאוד', urgent: true, can_decide: true })]))
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('אישור במקום מרכזת', () => {
  it.each([[T.superRole.approve, T.superRole.confirmApprove, true], [T.superRole.reject, T.superRole.confirmReject, false]])('%s רק בקשה שמותר, ורק אחרי שנכתבה סיבה', async (button, confirm, approve) => {
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter><ToastProvider><SuperRequests /></ToastProvider></MemoryRouter></QueryClientProvider>)
    await screen.findByText('רגילה')
    expect(screen.getByText(T.superRole.notYet)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: button }))
    const send = screen.getByRole('button', { name: confirm }) as HTMLButtonElement
    expect(send.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText(T.superRole.reason), { target: { value: 'המרכזת חולה' } })
    fireEvent.click(send)
    await waitFor(() => expect(fetchMock.mock.calls.some(([, i]) => i?.method === 'POST')).toBe(true))
    const [, init] = fetchMock.mock.calls.find(([, i]) => i?.method === 'POST')!
    expect(JSON.parse(init.body)).toEqual({ type: 'postpone', id: 2, approve, reason: 'המרכזת חולה' })
  })

  it('בקשה שבוטלה בבדיקה החוזרת לא מוצגת כאושרה', async () => {
    fetchMock.mockImplementation(async (_u: string, init?: RequestInit) => init?.method === 'POST'
      ? json({ ok: true, status: 'cancelled', reason: 'נוצרה התנגשות חדשה' })
      : json([row({ id: 2, type: 'approval', title: 'מבחן שזז', urgent: true, can_decide: true })]))
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter><ToastProvider><SuperRequests /></ToastProvider></MemoryRouter></QueryClientProvider>)
    await screen.findByText('מבחן שזז')
    fireEvent.click(screen.getByRole('button', { name: T.superRole.approve }))
    fireEvent.change(screen.getByLabelText(T.superRole.reason), { target: { value: 'המרכזת חולה' } })
    fireEvent.click(screen.getByRole('button', { name: T.superRole.confirmApprove }))
    expect(await screen.findByText(T.superRole.cancelled('נוצרה התנגשות חדשה'))).toBeTruthy()
    expect(screen.queryByText(T.superRole.approved)).toBeNull()
  })
})
