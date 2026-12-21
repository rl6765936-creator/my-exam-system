// @vitest-environment jsdom
// התוצאות שלי (056, U1): ✅ עברה בהצלחה (נעול) / לא עברה / ❌ לא עשתה מבחן עם קישור להשלמה, בלי ציון.
import { cleanup, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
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
  render(<MemoryRouter><QueryClientProvider client={qc}><StudentResults /></QueryClientProvider></MemoryRouter>)
}

describe('התוצאות שלי', () => {
  it('מציג עברה, לא עברה ולא עשתה מבחן עם צבע וסימן מתאימים', async () => {
    renderPage([
      { event_id: 1, title: 'מבחן א', date: '2026-12-01', subject: 'תכנות', status: 'passed', result: 'עברה בהצלחה', locked: true },
      { event_id: 2, title: 'מבחן ב', date: '2026-12-02', subject: 'תכנות', status: 'failed', result: 'לא עברה', locked: false },
      { event_id: 3, title: 'מבחן ג', date: '2026-12-03', subject: null, status: 'absent', result: 'לא עשתה מבחן, יש להשלים', locked: false },
    ])
    expect((await screen.findByText('עברה בהצלחה')).className).toBe('sv-chip sv-ok')
    expect(screen.getByText('לא עברה').className).toBe('sv-chip sv-bad')
    expect(screen.getByText('לא עשתה מבחן, יש להשלים').className).toBe('sv-chip sv-bad')
    expect(screen.getAllByText(T.attendance.me.locked)).toHaveLength(1) // רק המבחן שעברה נעול
    const link = screen.getByRole('link', { name: T.attendance.me.toMakeup })
    expect(link.getAttribute('href')).toBe('/me/makeups')
    expect(screen.queryByText(T.attendance.cols.score)).toBeNull()
  })

  it('בלי רשימות מאושרות – הודעה שאין עדיין תוצאות', async () => {
    renderPage([])
    expect(await screen.findByText(T.attendance.me.empty)).toBeTruthy()
  })
})
