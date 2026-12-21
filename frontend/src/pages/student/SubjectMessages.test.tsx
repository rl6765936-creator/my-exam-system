// @vitest-environment jsdom
// "הודעות מהמרכזות" (V5): כפתור עם מונה, חלונית עם "ראיתי", הודעה שסומנה עוברת ל"נקראו".
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SubjectMessagesButton, type SubjectMessage } from './SubjectMessages'

const mk = (id: number, name: string, seen = false): SubjectMessage =>
  ({ coordinator_id: id, coordinator: name, subjects: ['גרפיקה'], message: `הודעה של ${name}`, seen })

function setup(initial: SubjectMessage[]) {
  let rows = initial
  const fetchMock = vi.fn((url: string, init?: RequestInit) => {
    let body: unknown = rows
    if (init?.method === 'POST') {
      const id = Number(/subject-messages\/(\d+)\/seen/.exec(url)?.[1])
      rows = rows.map((r) => (r.coordinator_id === id ? { ...r, seen: true } : r))
      body = rows.find((r) => r.coordinator_id === id)
    }
    return Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } }))
  })
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><SubjectMessagesButton /></QueryClientProvider>)
  return fetchMock
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('הודעות מהמרכזות', () => {
  it('בלי הודעות לא מוצג כלום', async () => {
    const f = setup([])
    await waitFor(() => expect(f).toHaveBeenCalled())
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('הכפתור מציג מונה של הודעות שלא נקראו, ושם נגיש', async () => {
    setup([mk(1, 'חנה'), mk(2, 'מרים'), mk(3, 'דבורה', true)])
    const b = await screen.findByRole('button', { name: 'הודעות מהמרכזות, 2 לא נקראו' })
    expect(b.textContent).toContain('2')
  })

  it('הכול נקרא: אין מונה', async () => {
    setup([mk(3, 'דבורה', true)])
    const b = await screen.findByRole('button', { name: 'הודעות מהמרכזות, הכול נקרא' })
    expect(b.querySelector('.cnt')).toBeNull()
  })

  it('החלונית: מודאלית, ראיתי שולח לשרת, ההודעה עוברת ל"נקראו" והמונה יורד, Escape סוגרת', async () => {
    const f = setup([mk(1, 'חנה'), mk(2, 'מרים'), mk(3, 'דבורה', true)])
    fireEvent.click(await screen.findByRole('button', { name: /הודעות מהמרכזות, 2/ }))
    const dlg = await screen.findByRole('dialog')
    expect(dlg.getAttribute('aria-modal')).toBe('true')
    expect(within(dlg).getByText('הודעה של חנה')).toBeTruthy()
    const read = within(dlg).getByRole('list', { name: 'נקראו' })
    expect(within(read).getByText('הודעה של דבורה')).toBeTruthy()

    await new Promise((r) => setTimeout(r, 450))  // מעבר לחלון ההגנה אחרי הפתיחה
    const chk = within(dlg).getByRole('checkbox', { name: 'ראיתי את ההודעה של חנה' }) as HTMLInputElement
    expect(chk.checked).toBe(false)
    fireEvent.click(chk)
    await waitFor(() => expect(within(screen.getByRole('list', { name: 'נקראו' })).getByText('הודעה של חנה')).toBeTruthy())
    const posts = f.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === 'POST')
    expect(posts.map((c) => String(c[0]))).toEqual(['http://localhost:8000/api/me/subject-messages/1/seen'])
    // מרים נשארה בלי סימון
    expect((within(dlg).getByRole('checkbox', { name: 'ראיתי את ההודעה של מרים' }) as HTMLInputElement).checked).toBe(false)

    fireEvent.keyDown(dlg, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(await screen.findByRole('button', { name: 'הודעות מהמרכזות, 1 לא נקראו' })).toBeTruthy()
  })

  it('פתיחת החלונית לא שולחת "ראיתי" ולא משנה את המונה; לחיצה מיד אחרי הפתיחה לא מסמנת', async () => {
    const f = setup([mk(1, 'חנה'), mk(2, 'מרים')])
    const b = await screen.findByRole('button', { name: 'הודעות מהמרכזות, 2 לא נקראו' })
    fireEvent.click(b)
    const dlg = await screen.findByRole('dialog')
    const posts = () => f.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === 'POST')
    expect(posts()).toHaveLength(0)
    expect(b.getAttribute('aria-label')).toBe('הודעות מהמרכזות, 2 לא נקראו')
    fireEvent.click(within(dlg).getByRole('checkbox', { name: 'ראיתי את ההודעה של חנה' }))  // הקשה כפולה
    await new Promise((r) => setTimeout(r, 50))
    expect(posts()).toHaveLength(0)
    expect(within(dlg).queryByRole('list', { name: 'נקראו' })).toBeNull()
  })
})
