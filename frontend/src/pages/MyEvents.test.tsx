// @vitest-environment jsdom
// "האירועים שלי" (משימה 017): המרכזת רואה את האירועים שבאחריותה, ופותחת מכאן אירוע חדש.
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import MyEvents from './MyEvents'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const EVENT = {
  id: 7, title: 'מבחן בלקויות למידה', type: 'internal_exam', date: '2027-03-10', time: '09:00',
  group: 'חינוך מיוחד', students_count: 12, status: 'published', status_label: 'מפורסם', list_status: 'none',
}

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>
}

function renderPage(rows: unknown[]) {
  const fetchMock = vi.fn().mockResolvedValue(
    new Response(JSON.stringify(rows), { status: 200, headers: { 'content-type': 'application/json' } }))
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/coordinator/events']}>
        <Routes>
          <Route path="/coordinator/events" element={<MyEvents />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return fetchMock
}

describe('האירועים שלי', () => {
  it('מציג את האירועים מהשרת עם הסטטוס', async () => {
    const fetchMock = renderPage([EVENT, { ...EVENT, id: 8, title: 'הגשת עבודה', status: 'pending_approval', status_label: 'ממתין לאישור' }])
    expect(await screen.findByText('מבחן בלקויות למידה')).toBeTruthy()
    expect(screen.getByText('מפורסם').className).toBe('tag ok')
    expect(screen.getByText('ממתין לאישור').className).toBe('tag mark')
    expect(screen.getAllByText('חינוך מיוחד', { selector: 'td' })).toHaveLength(2)
    expect(String(fetchMock.mock.calls[0][0])).toContain('/events?scope=mine')
  })

  it('כשאין אירועים מוצגת הודעה', async () => {
    renderPage([])
    expect(await screen.findByText('אין אירועים')).toBeTruthy()
  })

  it('כפתור "אירוע חדש" פותח את הטופס', async () => {
    renderPage([])
    fireEvent.click(await screen.findByRole('button', { name: /אירוע חדש/ }))
    expect(screen.getByTestId('where').textContent).toBe('/events/new')
  })

  it('לחיצה על שורה פותחת את האירוע', async () => {
    renderPage([EVENT])
    fireEvent.click(await screen.findByText('מבחן בלקויות למידה'))
    expect(screen.getByTestId('where').textContent).toBe('/events/7')
  })

  it('אריחי המדדים נספרים מהרשימה, והסינון הפעיל מסומן', async () => {
    renderPage([EVENT, { ...EVENT, id: 8, list_status: 'approved' }, { ...EVENT, id: 9, list_status: 'pending', date: '2020-01-01' }])
    expect((await screen.findByTestId('tile-total')).textContent).toContain('3')
    expect(screen.getByTestId('tile-pending').textContent).toContain('1')
    expect(screen.getByTestId('tile-approved').textContent).toContain('1')
    expect(screen.getByRole('button', { name: 'הכול' }).getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByRole('button', { name: /ממתינות לרשימת מי שלא עברה/ }))
    expect(screen.getByRole('button', { name: /ממתינות לרשימת מי שלא עברה/ }).getAttribute('aria-pressed')).toBe('true')
  })
})
