// @vitest-environment jsdom
// ההשלמות שלי (M3, #148 חלקים 028–029): כרטיס לכל חובה פתוחה, פעולה הבאה לפי הסטטוס, בקשה אחת לכמה חובות.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../../texts'
import { ToastProvider } from '../../ui'
import StudentMakeups, { type DutyCard } from './StudentMakeups'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const M = T.makeups
const base = { event_date: '2026-12-01', reason: 'נעדרת', reason_code: 'absent', request_opened_at: null, request_id: null, attempts: 0 }
const CARDS: DutyCard[] = [
  { ...base, id: 1, subject: 'לקויות למידה', event: 'לקויות למידה', status: null, status_label: 'טרם הוגשה בקשה', next_action: 'request' },
  { ...base, id: 2, subject: 'דידקטיקה', event: 'דידקטיקה', status: null, status_label: 'טרם הוגשה בקשה', next_action: 'request', attempts: 1 },
  { ...base, id: 3, subject: 'שמואל', event: 'שמואל', status: 'awaiting_eligibility', status_label: 'ממתינה לאישור המרכזת',
    next_action: null, attempts: 1, request_opened_at: '2026-12-10T09:00:00', request_id: 30 },
  { ...base, id: 4, subject: 'הלכה', event: 'הלכה', reason: 'דחייה מאושרת', reason_code: 'postponement_approved',
    status: 'awaiting_session_choice', status_label: 'אפשר לבחור מועד', next_action: 'pick', attempts: 1,
    request_opened_at: '2026-12-11T09:00:00', request_id: 40 },
]

function setup() {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') return json({ batch_id: 'b', requests: [] })
    expect(String(url)).toContain('/me/duties')
    return json({ cards: CARDS, call_options: [] })
  })
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><StudentMakeups /></ToastProvider></QueryClientProvider>)
  return fetchMock
}

describe('ההשלמות שלי', () => {
  it('כרטיס עם עילה, סטטוס בניסוח לתלמידה, ניסיונות ותאריך פתיחת הבקשה', async () => {
    setup()
    expect(await screen.findByText('ממתינה לאישור המרכזת')).toBeTruthy()
    expect(screen.getByText('אפשר לבחור מועד')).toBeTruthy()
    expect(screen.getByText(/דחייה מאושרת/)).toBeTruthy()
    expect(screen.getAllByText(new RegExp(M.openedAt))).toHaveLength(2)
  })

  it('הפעולה הבאה משתנה לפי הסטטוס', async () => {
    setup()
    await screen.findByText('דידקטיקה')
    expect(screen.getByLabelText(M.select('לקויות למידה'))).toBeTruthy()
    expect(screen.queryByLabelText(M.select('שמואל'))).toBeNull()
    expect(screen.queryByLabelText(M.select('הלכה'))).toBeNull()
    expect(screen.getAllByRole('button', { name: M.pick })).toHaveLength(1)
  })

  it('סימון כמה חובות ושליחה אחת', async () => {
    const fetchMock = setup()
    await screen.findByText('דידקטיקה')
    fireEvent.click(screen.getByLabelText(M.select('לקויות למידה')))
    fireEvent.click(screen.getByLabelText(M.select('דידקטיקה')))
    fireEvent.click(screen.getByRole('button', { name: M.send(2) }))
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => c[1]?.method === 'POST')).toBe(true))
    const call = fetchMock.mock.calls.find((c) => c[1]?.method === 'POST')!
    expect(String(call[0])).toContain('/makeup-requests')
    expect(JSON.parse(String(call[1]!.body))).toEqual({ duty_ids: [1, 2] })
  })
})

describe('חזרה ליום המקורי של מבחן קודש (C2, #166)', () => {
  it('הכפתור מופיע רק כשהשעות מאפשרות, ושולח לנקודה הנכונה', async () => {
    const card: DutyCard = { ...base, id: 7, subject: 'השקפה', event: 'השקפה', reason: 'דחייה מאושרת', reason_code: 'postponement_approved',
      status: 'awaiting_session_choice', status_label: 'אפשר לבחור מועד', next_action: 'pick', can_return_to_original: true }
    const plain: DutyCard = { ...card, id: 8, subject: 'הלכה', event: 'הלכה', can_return_to_original: false }
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      if (init?.method === 'POST') return json({ ok: true })
      return json({ cards: [card, plain], call_options: [] })
    })
    vi.stubGlobal('fetch', fetchMock)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><ToastProvider><StudentMakeups /></ToastProvider></QueryClientProvider>)
    const btns = await screen.findAllByRole('button', { name: T.makeups.returnToOriginal })
    expect(btns).toHaveLength(1)
    fireEvent.click(btns[0])
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, i]) => String(u).endsWith('/me/makeups/7/return-to-original') && (i as RequestInit)?.method === 'POST')).toBe(true))
  })
})
