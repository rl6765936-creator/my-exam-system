// @vitest-environment jsdom
// המזכירות פותחת בקשת השלמה בשם תלמידה (M3, #148 חלק 030; FIX7, #207: יום וסיבה כמו אצל התלמידה).
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { OpenRequestModal } from './OpenRequestModal'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const M = T.makeups

const DUTIES = [
  { id: 1, event: 'לקויות למידה', event_date: '2026-12-01', subject: 'לקויות', reason_label: 'נעדרה', status: 'open', active_request: null },
  { id: 2, event: 'דידקטיקה', event_date: '2026-11-20', subject: 'דידקטיקה', reason_label: 'לא עברה', status: 'in_progress',
    active_request: { status_label: 'ממתינה לאישור המרכזת', opened_by: 'שרה' } },
  { id: 3, event: 'ספר שמואל', event_date: '2026-11-10', subject: 'תנך', reason_label: 'נעדרה', status: 'closed_passed', active_request: null },
]
const OPTIONS = { slots: [{ id: 50, date: '2027-01-10', time: '14:30', full: false }], reasons: ['מחלה', 'אחר'], other_reason: 'אחר' }

describe('פתיחת בקשה בשם תלמידה', () => {
  it('לכל חובה בלי בקשה פעילה: בחירת יום וסיבה, ונשלחת בנתיב של המזכירות (לא במסלול הישן)', async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') return json({ request_id: 9, status: 'awaiting_eligibility' })
      if (String(url).includes('/makeup-requests/duties/1/slots')) return json(OPTIONS)
      expect(String(url)).toContain('/students/7/debts')
      return json(DUTIES)
    })
    vi.stubGlobal('fetch', fetchMock)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}><ToastProvider>
        <OpenRequestModal student={{ id: 7, name: 'דבורה כהן' }} onClose={() => {}} />
      </ToastProvider></QueryClientProvider>,
    )
    await screen.findByText('לקויות למידה')
    expect(screen.queryByText('ספר שמואל')).toBeNull()
    expect(screen.queryByRole('button', { name: M.onBehalfOpen('דידקטיקה') })).toBeNull()
    expect(screen.getByText(`${M.activeRequest}: ממתינה לאישור המרכזת`)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: M.onBehalfOpen('לקויות למידה') }))
    fireEvent.click(await screen.findByRole('button', { pressed: false, name: /14:30/ }))
    fireEvent.change(screen.getByLabelText(M.chooseReason), { target: { value: 'מחלה' } })
    fireEvent.click(screen.getByRole('button', { name: M.sendRequest }))
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => c[1]?.method === 'POST')).toBe(true))
    const call = fetchMock.mock.calls.find((c) => c[1]?.method === 'POST')!
    expect(String(call[0])).toContain('/makeup-requests/duties/1/request')
    expect(JSON.parse(String(call[1]!.body))).toEqual({ slot_id: 50, reason: 'מחלה', reason_text: null })
  })
})
