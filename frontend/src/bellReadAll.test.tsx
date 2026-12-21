// @vitest-environment jsdom
// פעמון ההתראות: "סימון הכול כנקרא" שולח POST, טוען מחדש את המונה והרשימה, ואם השרת נכשל – מודיע ולא נבלע.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Shell } from './App'
import { ToastProvider } from './ui'

const auth = vi.hoisted(() => ({
  current: {
    me: { id: 9, full_name: 'שרה', settings: {}, subjects: [], specializations: [], groups: [], unavailable: null, substituting: [], idle_logout_minutes: null },
    has: (...r: string[]) => r.includes('secretary'), logout: () => {}, refresh: () => {},
  } as any,
}))
vi.mock('./auth', () => ({ useAuth: () => auth.current }))

const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { 'content-type': 'application/json' } })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

function setup(failPost: boolean) {
  let read = false
  const mk = (id: number, kind: string) => ({ id, kind, title: 'התראה ' + id, read, urgent: false, created_at: '2027-01-10T10:00:00' })
  const f = vi.fn(async (u: string, init?: RequestInit) => {
    if (init?.method === 'POST' && String(u).endsWith('/notifications/read-all')) {
      if (failPost) return json({ code: 'server_error', message_he: 'תקלה בשרת' }, 500)
      read = true
      return json({ ok: true })
    }
    if (String(u).endsWith('/notifications')) return json({ items: [mk(1, 'event_new'), mk(2, 'event_moved'), mk(3, 'digest')], unread: read ? 0 : 3 })
    return json({ items: [], unread: 0 })
  })
  vi.stubGlobal('fetch', f)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><MemoryRouter initialEntries={['/debts']}><Shell><div /></Shell></MemoryRouter></ToastProvider></QueryClientProvider>)
  return f
}
const posts = (f: ReturnType<typeof vi.fn>) => f.mock.calls.filter(([, i]) => (i as RequestInit | undefined)?.method === 'POST')

describe('סימון הכול כנקרא בפעמון', () => {
  it('שולח POST, והמונה והרשימה מתאפסים אחרי הטעינה מחדש (כל סוגי ההתראות)', async () => {
    const f = setup(false)
    expect((await screen.findByRole('img', { name: /3/ })).textContent).toBe('3')
    fireEvent.click(screen.getByRole('button', { name: 'עדכונים' }))
    expect(document.querySelectorAll('.pi.unread').length).toBe(3)
    fireEvent.click(screen.getByRole('button', { name: 'סימון הכול כנקרא' }))
    await waitFor(() => expect(document.querySelectorAll('.pi.unread').length).toBe(0))
    expect(screen.queryByRole('img', { name: /3/ })).toBeNull()
    expect(posts(f).map(([u]) => String(u))).toEqual([expect.stringContaining('/notifications/read-all')])
  })

  it('כשהשרת נכשל מוצגת הודעת שגיאה, ההתראות נשארות לא נקראות', async () => {
    setup(true)
    await screen.findByRole('img', { name: /3/ })
    fireEvent.click(screen.getByRole('button', { name: 'עדכונים' }))
    fireEvent.click(screen.getByRole('button', { name: 'סימון הכול כנקרא' }))
    expect(await screen.findByText('תקלה בשרת')).toBeTruthy()
    expect(document.querySelectorAll('.pi.unread').length).toBe(3)
  })

  it('הרשימה נסגרת ב-Escape וגם בלחיצה מחוץ לה', async () => {
    setup(false)
    await screen.findByRole('img', { name: /3/ })
    const bell = screen.getByRole('button', { name: 'עדכונים' })
    fireEvent.click(bell)
    expect(document.querySelector('.pop')).not.toBeNull()
    fireEvent.keyDown(document.body, { key: 'Escape' })
    expect(document.querySelector('.pop')).toBeNull()
    fireEvent.click(bell)
    fireEvent.mouseDown(document.body)
    expect(document.querySelector('.pop')).toBeNull()
  })
})
