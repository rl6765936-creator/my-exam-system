// @vitest-environment jsdom
// המזכירות פותחת בקשת השלמה בשם תלמידה (M3, #148 חלק 030).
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
    active_request: { status_label: 'ממתינה לזכאות', opened_by: 'שרה' } },
  { id: 3, event: 'ספר שמואל', event_date: '2026-11-10', subject: 'תנך', reason_label: 'נעדרה', status: 'closed_passed', active_request: null },
  { id: 4, event: 'הלכה', event_date: '2026-11-12', subject: 'הלכה', reason_label: 'נעדרה', status: 'open', active_request: null },
]

describe('פתיחת בקשה בשם תלמידה', () => {
  it('רק חובות פתוחות בלי בקשה פעילה ניתנות לסימון, ונשלחות בבקשה אחת עם התלמידה', async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') return json({ batch_id: 'b', requests: [] })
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
    expect(screen.queryByLabelText(M.select('דידקטיקה'))).toBeNull()
    expect(screen.getByText(`${M.activeRequest}: ממתינה לזכאות`)).toBeTruthy()
    fireEvent.click(screen.getByLabelText(M.select('לקויות למידה')))
    fireEvent.click(screen.getByLabelText(M.select('הלכה')))
    fireEvent.click(screen.getByRole('button', { name: M.onBehalfSend(2) }))
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => c[1]?.method === 'POST')).toBe(true))
    const call = fetchMock.mock.calls.find((c) => c[1]?.method === 'POST')!
    expect(String(call[0])).toContain('/makeup-requests')
    expect(JSON.parse(String(call[1]!.body))).toEqual({ duty_ids: [1, 4], student_id: 7 })
  })
})
