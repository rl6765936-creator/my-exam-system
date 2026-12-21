// @vitest-environment jsdom
// חיפוש מהיר (U6, #445): פתיחה ב-Ctrl+K (גם במקלדת עברית) ובכפתור, תוצאות מקובצות לפי סוג, ניווט במקלדת
// עם aria-activedescendant, Enter מוביל לקישור (עם prefill ב-state), ת"ז מוסתרת, ו"לא נמצא דבר".
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import QuickSearch from './QuickSearch'
import { T } from '../texts'

const Q = T.quickSearch
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const item = (o: Partial<Record<string, unknown>>) => ({ sub: null, prefill: null, national_id: null, date: null, ...o })

const FOUND = {
  q: 'כהנ',
  students: [item({ kind: 'student', id: 7, title: 'חיה כהן', sub: "שנה א' – כיתה 1", link: '/secretary/students', prefill: 'חיה כהן', national_id: '300012345' })],
  events: [item({ kind: 'event', id: 12, title: 'מבחן כהנים', sub: 'מבחן פנימי · מפורסם', link: '/events/12', date: '2027-03-10' })],
  groups: [],
  users: [item({ kind: 'user', id: 5, title: 'מרים כהן', sub: 'coordinator', link: '/board?owner=5' })],
}
const EMPTY = { q: 'זזז', students: [], events: [], groups: [], users: [] }

function Where() {
  const loc = useLocation()
  return <div data-testid="where">{loc.pathname + loc.search}|{(loc.state as any)?.prefill ?? ''}</div>
}

function setup(answer: unknown) {
  const urls: string[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string) => { urls.push(String(url)); return json(answer) }))
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/home']}>
        <QuickSearch />
        <Routes><Route path="*" element={<Where />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { urls }
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const input = () => screen.getByRole('combobox', { name: Q.label }) as HTMLInputElement

describe('חיפוש מהיר', () => {
  it('נפתח ב-Ctrl+K, גם כשהמקלדת בעברית (המקש K), וב-⌘K', () => {
    setup(EMPTY)
    expect(screen.queryByRole('dialog')).toBeNull()
    fireEvent.keyDown(window, { key: 'ל', code: 'KeyK', ctrlKey: true })
    expect(screen.getByRole('dialog', { name: Q.title })).toBeTruthy()
    fireEvent.keyDown(input(), { key: 'Escape' })
    expect(screen.queryByRole('dialog')).toBeNull()
    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    expect(screen.getByRole('dialog', { name: Q.title })).toBeTruthy()
  })

  it('פחות מ-2 תווים: הודעה, בלי פנייה לשרת', async () => {
    const { urls } = setup(EMPTY)
    fireEvent.click(screen.getByRole('button', { name: new RegExp(Q.open) }))
    fireEvent.change(input(), { target: { value: 'כ' } })
    await new Promise((r) => setTimeout(r, 300))
    expect(screen.getByRole('status').textContent).toBe(Q.minChars)
    expect(urls.filter((u) => u.includes('/search'))).toEqual([])
  })

  it('תוצאות מקובצות, חצים מזיזים את הבחירה, Enter מוביל לקישור עם prefill, ות"ז מוסתרת', async () => {
    const { urls } = setup(FOUND)
    fireEvent.click(screen.getByRole('button', { name: new RegExp(Q.open) }))
    fireEvent.change(input(), { target: { value: 'כהן' } })
    const list = await screen.findByRole('listbox')
    await within(list).findByText('חיה כהן')
    expect(urls.some((u) => u.includes(`/search?q=${encodeURIComponent('כהן')}`))).toBe(true)
    // שלוש קבוצות עם כותרת (בלי "כיתות וקבוצות", שאין בה תוצאות)
    const groups = within(list).getAllByRole('group')
    expect(groups.map((g) => g.getAttribute('aria-labelledby') && document.getElementById(g.getAttribute('aria-labelledby')!)?.textContent))
      .toEqual([Q.kinds.students, Q.kinds.events, Q.kinds.users])
    expect(screen.getByRole('status').textContent).toBe(Q.results(3))
    // ת"ז רק מוסתרת
    expect(list.textContent).toContain('*****2345')
    expect(list.textContent).not.toContain('300012345')
    expect(list.textContent).toContain(Q.userKinds.coordinator)

    const opts = within(list).getAllByRole('option')
    expect(input().getAttribute('aria-activedescendant')).toBe(opts[0].id)
    expect(opts[0].getAttribute('aria-selected')).toBe('true')
    fireEvent.keyDown(input(), { key: 'ArrowDown' })
    expect(input().getAttribute('aria-activedescendant')).toBe(opts[1].id)
    fireEvent.keyDown(input(), { key: 'ArrowUp' })
    fireEvent.keyDown(input(), { key: 'ArrowUp' }) // מהראשונה – לאחרונה
    expect(input().getAttribute('aria-activedescendant')).toBe(opts[2].id)
    fireEvent.keyDown(input(), { key: 'Home' })
    fireEvent.keyDown(input(), { key: 'Enter' })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByTestId('where').textContent).toBe('/secretary/students|חיה כהן')
  })

  it('לחיצה על תוצאה מובילה לדף שלה', async () => {
    setup(FOUND)
    fireEvent.click(screen.getByRole('button', { name: new RegExp(Q.open) }))
    fireEvent.change(input(), { target: { value: 'כהן' } })
    fireEvent.click(await screen.findByText('מרים כהן'))
    expect(screen.getByTestId('where').textContent).toBe('/board?owner=5|')
  })

  it('בלי תוצאות: "לא נמצא דבר עבור …"', async () => {
    setup(EMPTY)
    fireEvent.click(screen.getByRole('button', { name: new RegExp(Q.open) }))
    fireEvent.change(input(), { target: { value: 'זזז' } })
    await waitFor(() => expect(screen.getByRole('status').textContent).toBe(Q.nothing('זזז')))
    expect(input().getAttribute('aria-expanded')).toBe('false')
    await act(async () => { fireEvent.keyDown(input(), { key: 'Enter' }) }) // אין מה לפתוח – החלונית נשארת
    expect(screen.getByRole('dialog')).toBeTruthy()
  })
})
