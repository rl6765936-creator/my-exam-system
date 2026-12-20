// @vitest-environment jsdom
// חלונית העדכונים של התלמידה (S2 #168, עסקי §5.2.3): קופצת רק כשיש עדכונים, "קיבלתי" קוראת הכול, X רק סוגרת.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import UpdatesPopup from './UpdatesPopup'
import { UPDATES_SEEN_KEY } from './updates'

const NOTES = [
  { id: 1, kind: 'event_new', title: 'מבחן חדש: תנ"ך', body: 'יום ראשון, 17.1.2027 בשעה 09:00', link: '/me?event=5', read: false, created_at: '2027-01-14T10:00:00' },
  { id: 2, kind: 'event_cancelled', title: 'מבחן באנגלית בוטל', body: null, link: '/me', read: false, created_at: '2027-01-14T11:00:00' },
]

function setup(items: unknown[]) {
  const fetchMock = vi.fn((url: string, init?: RequestInit) => {
    const body = init?.method === 'POST' ? { ok: true } : { items, unread: items.length }
    return Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } }))
  })
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><UpdatesPopup /></MemoryRouter>
    </QueryClientProvider>,
  )
  return fetchMock
}
const posts = (f: ReturnType<typeof vi.fn>) => f.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === 'POST')

beforeEach(() => sessionStorage.clear())
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('חלונית העדכונים', () => {
  it('קופצת עם כל העדכונים שלא נקראו ברשימה אחת, וטוענת אותם מ-/me/notifications?unread=true', async () => {
    const f = setup(NOTES)
    expect(await screen.findByText('2 עדכונים חדשים')).toBeTruthy()
    expect(screen.getByText('מבחן חדש: תנ"ך')).toBeTruthy()
    expect(screen.getByText('מבחן באנגלית בוטל')).toBeTruthy()
    expect(screen.getByText('אירוע חדש')).toBeTruthy()
    expect(String(f.mock.calls[0][0])).toContain('/me/notifications?unread=true')
  })

  it('לא קופצת כשאין עדכונים', async () => {
    const f = setup([])
    await waitFor(() => expect(f).toHaveBeenCalled())
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('לא קופצת פעם שנייה באותה כניסה', () => {
    sessionStorage.setItem(UPDATES_SEEN_KEY, '1')
    const f = setup(NOTES)
    expect(f).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('"קיבלתי" קוראת את כולם בשרת וסוגרת', async () => {
    const f = setup(NOTES)
    fireEvent.click(await screen.findByText('קיבלתי'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(posts(f).map(([u]) => String(u))).toEqual([expect.stringContaining('/me/notifications/read-all')])
  })

  it('X סוגרת בלי לקרוא לשרת, כך שהעדכונים נשארים במונה', async () => {
    const f = setup(NOTES)
    fireEvent.click(await screen.findByLabelText('סגירה'))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(posts(f)).toHaveLength(0)
    expect(sessionStorage.getItem(UPDATES_SEEN_KEY)).toBe('1')
  })

  it('לעדכון על אירוע יש כפתור פתיחה, ולעדכון על אירוע שבוטל אין', async () => {
    setup(NOTES)
    await screen.findByText('2 עדכונים חדשים')
    expect(screen.getAllByText('לפתיחה')).toHaveLength(1)
  })
})
