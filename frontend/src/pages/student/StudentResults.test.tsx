// @vitest-environment jsdom
// התוצאות שלי (056): עברה / לא עברה / נעדרה, בלי ציון; לפני אישור הרשימה אין שורה.
import { cleanup, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../../texts'
import { StudentResults } from './StudentLists'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function renderPage(rows: unknown[]) {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
    new Response(JSON.stringify(rows), { status: 200, headers: { 'content-type': 'application/json' } })))
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><StudentResults /></QueryClientProvider>)
}

describe('התוצאות שלי', () => {
  it('מציג עברה, לא עברה ונעדרה עם צבע מתאים', async () => {
    renderPage([
      { event_id: 1, title: 'מבחן א', date: '2026-12-01', subject: 'תכנות', status: 'passed', result: 'עברה' },
      { event_id: 2, title: 'מבחן ב', date: '2026-12-02', subject: 'תכנות', status: 'failed', result: 'לא עברה' },
      { event_id: 3, title: 'מבחן ג', date: '2026-12-03', subject: null, status: 'absent', result: 'נעדרה' },
    ])
    expect((await screen.findByText('עברה')).className).toBe('tag ok')
    expect(screen.getByText('לא עברה').className).toBe('tag bad')
    expect(screen.getByText('נעדרה').className).toBe('tag bad')
    expect(screen.queryByText(T.attendance.cols.score)).toBeNull()
  })

  it('בלי רשימות מאושרות – הודעה שאין עדיין תוצאות', async () => {
    renderPage([])
    expect(await screen.findByText(T.attendance.me.empty)).toBeTruthy()
  })
})
