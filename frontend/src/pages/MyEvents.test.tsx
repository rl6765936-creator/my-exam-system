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
    // אירוע מפורסם עתידי בלשונית "קרובים"; ממתין לאישור בלשונית "טיוטות" עם תגית המצב
    fireEvent.click(screen.getByRole('tab', { name: /טיוטות/ }))
    expect(screen.getByText('ממתין לאישור').className).toBe('tag mark')
    expect(screen.getByText('הגשת עבודה')).toBeTruthy()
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

  it('פס התהליך ומונים בלשוניות נספרים מהרשימה, והסינון הפעיל מסומן', async () => {
    renderPage([EVENT, { ...EVENT, id: 8, list_status: 'approved' }, { ...EVENT, id: 9, list_status: 'pending', date: '2020-01-01' }])
    expect(await screen.findByRole('tab', { name: /קרובים/ })).toBeTruthy()
    expect(screen.getByRole('tab', { name: /קרובים/ }).textContent).toContain('2')
    expect(screen.getByRole('tab', { name: /עברו/ }).textContent).toContain('1')
    expect(screen.getByRole('list', { name: 'שלבי האירוע' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'הכול' }).getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByRole('button', { name: /ממתינות לרשימת מי שלא עברה/ }))
    expect(screen.getByRole('button', { name: /ממתינות לרשימת מי שלא עברה/ }).getAttribute('aria-pressed')).toBe('true')
  })

  it('כפתור עריכה פותח את טופס העריכה, ורק 8 לעמוד', async () => {
    renderPage([EVENT])
    fireEvent.click(await screen.findByRole('button', { name: /עריכה: מבחן בלקויות למידה/ }))
    expect(screen.getByTestId('where').textContent).toBe('/events/7/edit')
  })

  it('לא מוצגות יותר מ-8 שורות בעמוד', async () => {
    renderPage(Array.from({ length: 11 }, (_, i) => ({ ...EVENT, id: 20 + i, title: `אירוע ${i}` })))
    await screen.findByText('אירוע 0')
    expect(screen.getAllByRole('button', { name: /^עריכה:/ })).toHaveLength(8)
    fireEvent.click(screen.getByRole('button', { name: 'עמוד 2' }))
    expect(screen.getAllByRole('button', { name: /^עריכה:/ })).toHaveLength(3)
  })
})
