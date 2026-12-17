// @vitest-environment jsdom
// תור "שורות לטיפול" של המזכירות (011): שיוך לתלמידה או דחייה.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { ImportQueue, type QueueRow } from './Imports'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })

const ROW: QueueRow = {
  id: 11, import_id: 3, row_no: 6, kind: 'quiz', title: 'בחנים', raw: { 'ת"ז': '000000018', 'פריט': 'בוחן 3' },
  error: 'ת"ז לא קיימת במערכת', filename: 'quiz.xlsx', uploaded_by: 'חנה וולף', at: '2026-12-10T09:30:00',
}

/** שרת מדומה: התור, רשימת התלמידות ו-PATCH לשורה (אחרי טיפול התור מתרוקן) */
function server() {
  let handled = false
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const path = String(url).replace(/^.*\/api/, '')
    if (init?.method === 'PATCH') { handled = true; return json({ ok: true }) }
    if (path.startsWith('/students')) return json([{ id: 42, full_name: 'דבורה כהן', national_id: '300000015', home_class: 'א1' }])
    return json(handled ? [] : [ROW])
  })
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><ImportQueue /></ToastProvider></QueryClientProvider>)
  const patches = () => fetchMock.mock.calls.filter((c) => c[1]?.method === 'PATCH')
    .map((c) => [String(c[0]).replace(/^.*\/api/, ''), JSON.parse(String(c[1]!.body))])
  return { patches }
}

describe('תור שורות ייבוא', () => {
  it('מציג את השורה, הקובץ, מספר השורה ומי העלתה', async () => {
    server()
    expect(await screen.findByText('ת"ז לא קיימת במערכת')).toBeTruthy()
    expect(screen.getByText(/quiz\.xlsx · שורה 6/)).toBeTruthy()
    expect(screen.getByText(/העלתה: חנה וולף/)).toBeTruthy()
    expect(screen.getByText('*****0018')).toBeTruthy()  // ת"ז מוסתרת (החלטה 156)
    expect(screen.queryByText('000000018')).toBeNull()
  })

  it('שיוך לתלמידה שולח PATCH עם target_id והשורה יוצאת מהתור', async () => {
    const { patches } = server()
    fireEvent.click(await screen.findByRole('button', { name: T.imports.queue.assign }))
    fireEvent.click(await screen.findByRole('button', { name: /דבורה כהן/ }))
    await waitFor(() => expect(patches()).toEqual([['/import-rows/11', { target_id: 42 }]]))
    expect(await screen.findByText(T.imports.queue.empty)).toBeTruthy()
  })

  it('דחייה שולחת PATCH עם reject', async () => {
    const { patches } = server()
    fireEvent.click(await screen.findByRole('button', { name: T.imports.queue.reject }))
    await waitFor(() => expect(patches()).toEqual([['/import-rows/11', { reject: true }]]))
    expect(await screen.findByText(T.imports.queue.empty)).toBeTruthy()
  })
})
