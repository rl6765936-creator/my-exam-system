// @vitest-environment jsdom
// אישורים בשם מרכזת (R2, #241): המזכירה רק מאשרת, ורק מה שהשרת החזיר (מה שהמרכזת התירה).
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import OnBehalf from './OnBehalf'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const X = T.onBehalf
const QUEUE = {
  eligibility: [{ id: 7, student: 'רחל לוי', event: 'מבחן א', event_date: '2027-01-10', subject: 'חשבון', request_reason: 'מחלה', slot: { date: '2027-01-20', time: '14:00' } }],
  changes: [{ id: 3, request_id: 9, kind: 'change', reason: 'חתונה', student: 'שרה כהן', event: 'מבחן ב', coordinator: 'מרים', slot: 'יום א', new_slot: 'יום ב' }],
}

function setup(queue: unknown) {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => (init?.method === 'POST' ? json({ ok: true }) : json(queue)))
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><OnBehalf /></ToastProvider></QueryClientProvider>)
  return fetchMock
}

describe('אישורים בשם מרכזת', () => {
  it('בלי בקשות שהותרו: הודעת ריק', async () => {
    setup({ eligibility: [], changes: [] })
    expect(await screen.findByText(X.empty)).toBeTruthy()
  })

  it('אישור זכאות ואישור שינוי יום שולחים approve=true בלבד, בלי כפתור דחייה', async () => {
    const fetchMock = setup(QUEUE)
    expect(await screen.findByTestId('ob-item-e-7')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /דחייה|דחיית/ })).toBeNull()
    // הנבחרת הראשונה: זכאות
    fireEvent.click(screen.getByRole('button', { name: X.approve }))
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, i]) => String(u).endsWith('/makeup-requests/eligibility') && i?.method === 'POST')).toBe(true))
    const [, init] = fetchMock.mock.calls.find(([, i]) => i?.method === 'POST')!
    expect(JSON.parse(String(init!.body))).toEqual({ ids: [7], approve: true })
    // בחירת בקשת השינוי ואישורה
    fireEvent.click(screen.getByTestId('ob-item-c-3'))
    fireEvent.click(screen.getByRole('button', { name: X.approve }))
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/makeup-requests/changes/3/decide'))).toBe(true))
  })

  it('הסינון מציג רק זכאות או רק שינוי יום, ופירוט הבקשה מראה את הסיבה', async () => {
    setup(QUEUE)
    await screen.findByTestId('ob-item-e-7')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(T.staffSecretary.onBehalf.filterChanges) }))
    expect(screen.queryByTestId('ob-item-e-7')).toBeNull()
    expect(screen.getByTestId('ob-item-c-3')).toBeTruthy()
    expect(screen.getByText('חתונה')).toBeTruthy()
    expect(screen.getByText('יום ב')).toBeTruthy()
  })
})
