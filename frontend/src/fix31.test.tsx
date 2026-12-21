// @vitest-environment jsdom
// FIX31 (#282): לחיצה כפולה ביצירת מועד השלמה, בחירת יום שנתקעת על "טוען…", כפתור ההרצה בדמו לפי תפקיד,
// והודעת שגיאה כשסימון "טופל" נכשל.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { T } from './texts'
import { ToastProvider } from './ui'
import { Slots } from './pages/Slots'
import Demo from './pages/Demo'
import { DayDialog, onBehalfApi } from './pages/student/StudentMakeups'
import { HandledButton } from './components/HandledButton'

const auth = vi.hoisted(() => ({ current: {} as { me: unknown; has: (...r: string[]) => boolean } }))
vi.mock('./auth', () => ({ useAuth: () => auth.current }))
const role = (roles: string[]) => ({
  me: { id: 9, full_name: 'בודקת', groups: [], subjects: [] },
  has: (...r: string[]) => r.some((x) => roles.includes(x)),
})

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
const stubFetch = (h: (url: string, init?: RequestInit) => Response | Promise<Response>) => {
  const f = vi.fn(async (url: string, init?: RequestInit) => h(String(url), init))
  vi.stubGlobal('fetch', f)
  return f
}
const posts = (f: ReturnType<typeof stubFetch>) => f.mock.calls.filter((c) => c[1]?.method === 'POST')

function wrap(el: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><ToastProvider><MemoryRouter>{el}</MemoryRouter></ToastProvider></QueryClientProvider>)
}

const BASE = { coordinators: [], specializations: [], home_classes: [], subjects: [{ id: 1, name: 'לקויות למידה', coordinator_id: 5 }] }
const OUTBOX = { emails: [], calls: [] }

beforeEach(() => { auth.current = role(['secretary']) })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

// המסך טוען כמה רשימות לפני שהחלונית מוכנה, ולכן זמן ארוך יותר מברירת המחדל (5 שניות) למחשב עמוס
describe('יצירת מועד השלמה', { timeout: 20000 }, () => {
  it('לחיצה שנייה בזמן שהשמירה רצה לא שולחת בקשה נוספת, והכפתור נעול', async () => {
    let release: () => void = () => {}
    const f = stubFetch((url, init) => {
      if (init?.method === 'POST') return new Promise((r) => { release = () => r(json({ id: 1 })) })
      return url.includes('/basedata') ? json(BASE) : json([])
    })
    wrap(<Slots />)
    fireEvent.click(await screen.findByRole('button', { name: new RegExp(T.sessions.create) }))
    const dialog = screen.getByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText(T.sessions.date), { target: { value: '2099-03-03' } })
    fireEvent.click(await within(dialog).findByRole('checkbox', { name: /לקויות למידה/ }))
    const publish = within(dialog).getByRole('button', { name: T.sessions.publish })
    fireEvent.click(publish)
    fireEvent.click(publish)
    await waitFor(() => expect(posts(f)).toHaveLength(1))
    expect((publish as HTMLButtonElement).disabled).toBe(true)
    release()
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(posts(f)).toHaveLength(1)
  })

  it('אחרי שגיאה הכפתור נפתח שוב ואפשר לנסות שוב', async () => {
    const f = stubFetch((url, init) => (init?.method === 'POST'
      ? json({ code: 'error', message_he: 'היום הזה חג', details: null }, 400)
      : url.includes('/basedata') ? json(BASE) : json([])))
    wrap(<Slots />)
    fireEvent.click(await screen.findByRole('button', { name: new RegExp(T.sessions.create) }))
    const dialog = screen.getByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText(T.sessions.date), { target: { value: '2099-03-03' } })
    fireEvent.click(await within(dialog).findByRole('checkbox', { name: /לקויות למידה/ }))
    const publish = within(dialog).getByRole('button', { name: T.sessions.publish }) as HTMLButtonElement
    fireEvent.click(publish)
    await screen.findByText('היום הזה חג')
    await waitFor(() => expect(publish.disabled).toBe(false))
    fireEvent.click(publish)
    await waitFor(() => expect(posts(f)).toHaveLength(2))
  })
})

describe('חלונית בחירת יום להשלמה', () => {
  it('כשטעינת הימים נכשלת מוצגת השגיאה מהשרת ולא "טוען…"', async () => {
    stubFetch(() => json({ code: 'error', message_he: 'החובה לא נמצאה', details: null }, 404))
    wrap(<DayDialog card={{ id: 4, subject: 'מתמטיקה', next_action: 'request' }} mode="request" api={onBehalfApi(4)} onClose={() => {}} />)
    await screen.findByText('החובה לא נמצאה')
  })
})

describe('כלי דמו', () => {
  it('תפקיד-על לבדו לא רואה את כפתור הרצת המשימות היומיות (השרת מחזיר לו 403)', async () => {
    auth.current = role(['super_role'])
    stubFetch(() => json(OUTBOX))
    wrap(<Demo />)
    await screen.findByText('מיילים (0)')
    expect(screen.queryByRole('button', { name: /הרצת המשימות היומיות/ })).toBeNull()
  })

  it('מרכזת ומזכירה רואות את הכפתור', async () => {
    for (const r of ['coordinator', 'secretary']) {
      auth.current = role([r])
      stubFetch(() => json(OUTBOX))
      wrap(<Demo />)
      await screen.findByText('מיילים (0)')
      expect(screen.queryByRole('button', { name: /הרצת המשימות היומיות/ })).not.toBeNull()
      cleanup()
    }
  })
})

describe('כפתור "טופל"', () => {
  it('כשהסימון נכשל מוצגת השגיאה, ו-onDone לא נקרא', async () => {
    stubFetch(() => json({ code: 'forbidden', message_he: 'רק בעלת ההתראה יכולה לסמן', details: null }, 403))
    const onDone = vi.fn()
    wrap(<HandledButton id={3} needsAction onDone={onDone} />)
    fireEvent.click(screen.getByRole('button', { name: T.app.handled }))
    await screen.findByText('רק בעלת ההתראה יכולה לסמן')
    expect(onDone).not.toHaveBeenCalled()
    expect((screen.getByRole('button', { name: T.app.handled }) as HTMLButtonElement).disabled).toBe(false)
  })

  it('כשהסימון מצליח נקרא onDone', async () => {
    stubFetch(() => json({ ok: true }))
    const onDone = vi.fn()
    wrap(<HandledButton id={3} needsAction onDone={onDone} />)
    fireEvent.click(screen.getByRole('button', { name: T.app.handled }))
    await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1))
  })
})
