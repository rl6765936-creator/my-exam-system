// @vitest-environment jsdom
// FIX52 (#315): תקלה זמנית לא מנתקת, לחיצה על שם של קבוצת בחירה לא משנה אותה, וקישור עם תאריך מזיז לוח פתוח.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { Link, MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getToken, setToken } from './api'
import App from './App'
import { AuthCtx, AuthProvider, useAuth } from './auth'
import { addDays, weekStart } from './dates'
import Board from './pages/Board'
import Settings from './pages/Settings'
import { setRestDay } from './restDay'
import { T } from './texts'
import { Field, Seg, ToastProvider } from './ui'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
const stubFetch = (h: (url: string) => Response | Promise<Response>) => {
  const f = vi.fn(async (url: string) => h(String(url)))
  vi.stubGlobal('fetch', f)
  return f
}
const ME = {
  id: 5, username: 'miriam', full_name: 'מרים כהן', roles: ['coordinator'], perms: [], student_id: null, settings: {}, subjects: [],
  specializations: [], groups: [], unavailable: null, substituting: [], secretary_phone: '', postpone_reasons: [],
}

function wrap(el: ReactNode, path = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={[path]}>{el}</MemoryRouter></QueryClientProvider>)
}

beforeEach(() => { vi.stubGlobal('scrollTo', vi.fn()) })
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  setToken(null)
  setRestDay(null)
})

function Probe() {
  const { me, loading, refresh } = useAuth()
  return <div><p>{loading ? 'טוענת' : me ? me.full_name : 'אין משתמשת'}</p><button onClick={() => refresh()}>רענון</button></div>
}

describe('כישלון בטעינת "מי אני"', { timeout: 20000 }, () => {
  it.each([
    ['שבת וחג', () => json({ code: 'rest_day', message_he: 'המערכת סגורה', details: null }, 503)],
    ['שגיאת שרת', () => json({ code: 'server_error', message_he: 'שגיאה', details: null }, 500)],
    ['אין רשת', () => Promise.reject(new TypeError('Failed to fetch'))],
  ])('%s: הטוקן נשאר', async (_name, res) => {
    setToken('t1')
    stubFetch(res)
    wrap(<AuthProvider><Probe /></AuthProvider>)
    await screen.findByText('אין משתמשת')
    expect(getToken()).toBe('t1')
  })

  it('401 עדיין מנתק', async () => {
    setToken('t1')
    stubFetch(() => json({ code: 'unauthorized', message_he: 'יש להתחבר', details: null }, 401))
    wrap(<AuthProvider><Probe /></AuthProvider>)
    await screen.findByText('אין משתמשת')
    expect(getToken()).toBeNull()
  })

  it('רענון שנכשל באמצע העבודה לא מוציא מהמערכת', async () => {
    setToken('t1')
    let ok = true
    const f = stubFetch(() => (ok ? json(ME) : json({ code: 'server_error', message_he: 'שגיאה', details: null }, 500)))
    wrap(<AuthProvider><Probe /></AuthProvider>)
    await screen.findByText(ME.full_name)
    ok = false
    fireEvent.click(screen.getByRole('button', { name: 'רענון' }))
    await waitFor(() => expect(f).toHaveBeenCalledTimes(2))
    await new Promise((r) => setTimeout(r, 20))
    expect(screen.getByText(ME.full_name)).toBeTruthy()
    expect(getToken()).toBe('t1')
  })

  it('באתר מוצגת השגיאה עם "לנסות שוב", ולא מסך הכניסה', async () => {
    setToken('t1')
    let ok = false
    stubFetch((url) => {
      if (!ok) return Promise.reject(new TypeError('Failed to fetch'))
      return url.endsWith('/me') ? json({ ...ME, must_change_password: true }) : json([])
    })
    wrap(<AuthProvider><App /></AuthProvider>)
    expect((await screen.findByRole('alert')).textContent).toContain(T.errors.network)
    ok = true
    fireEvent.click(screen.getByRole('button', { name: T.app.retry }))
    await waitFor(() => expect(screen.queryByText(T.errors.network)).toBeNull())
    expect(getToken()).toBe('t1')
  })

  it('ממסך השגיאה אפשר לצאת (מחשב משותף)', async () => {
    setToken('t1')
    stubFetch(() => Promise.reject(new TypeError('Failed to fetch')))
    wrap(<AuthProvider><App /></AuthProvider>)
    fireEvent.click(await screen.findByRole('button', { name: T.app.logout }))
    expect(getToken()).toBeNull()
    expect(screen.queryByText(T.errors.network)).toBeNull()
  })
})

describe('שם של קבוצת בחירה', () => {
  it('לחיצה על השם לא בוחרת את הכפתור הראשון, והקבוצה מוכרזת בשמה', () => {
    const onChange = vi.fn()
    render(<Field as="group" label="תצוגה" hint="הסבר"><Seg value="b" onChange={onChange} options={[['a', 'ראשון'], ['b', 'שני']]} /></Field>)
    fireEvent.click(screen.getByText('תצוגה'))
    expect(onChange).not.toHaveBeenCalled()
    expect(screen.getByRole('group', { name: 'תצוגה' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'ראשון' }))
    expect(onChange).toHaveBeenCalledWith('a')
  })

  it('בהגדרות: לחיצה על שמות השדות לא משנה את הבחירות', () => {
    stubFetch(() => json({ coordinators: [] }))
    const me = { ...ME, settings: { landing: 'board', board_view: 'month' } }
    wrap(
      <AuthCtx.Provider value={{ me, has: (...r: string[]) => r.includes('coordinator') } as never}>
        <ToastProvider><Settings /></ToastProvider>
      </AuthCtx.Provider>,
    )
    const pressed = () => screen.getAllByRole('button').filter((b) => b.getAttribute('aria-pressed') === 'true').map((b) => b.textContent)
    const before = pressed()
    for (const l of [T.settings.landing, T.settings.boardView]) fireEvent.click(screen.getByText(l))
    expect(pressed()).toEqual(before)
    fireEvent.click(screen.getByRole('tab', { name: T.staffAdmin.settingsMailTitle }))
    const mailBefore = pressed()
    fireEvent.click(screen.getByText(T.settings.zones))
    expect(pressed()).toEqual(mailBefore)
    expect(screen.getAllByRole('checkbox').some((c) => (c as HTMLInputElement).checked)).toBe(false)
  })
})

describe('קישור ללוח עם תאריך', () => {
  it('מזיז לוח שכבר פתוח, גם בלחיצה חוזרת על אותו קישור', async () => {
    const DAY = '2031-03-10'
    const f = stubFetch((url) => json(url.includes('/basedata')
      ? { home_classes: [], specializations: [], subjects: [], coordinators: [] }
      : { events: [], makeup_sessions: [], holidays: [], load: {} }))
    wrap(
      <AuthCtx.Provider value={{ me: ME, has: (...r: string[]) => r.includes('coordinator') } as never}>
        <Link to={`/board?date=${DAY}`}>המבחן זז</Link><Board />
      </AuthCtx.Provider>, '/board',
    )
    const last = () => f.mock.calls.map((c) => String(c[0])).filter((u) => u.includes('/calendar/central')).at(-1)
    const shown = () => document.querySelector('.st-period')!.textContent
    fireEvent.click(screen.getByText('המבחן זז'))
    await waitFor(() => expect(last()).toContain(`start=${weekStart(DAY)}`))
    const atDay = shown()
    fireEvent.click(screen.getByRole('button', { name: T.staffBoard.next }))
    await waitFor(() => expect(last()).toContain(`start=${addDays(weekStart(DAY), 7)}`))
    expect(shown()).not.toBe(atDay)
    fireEvent.click(screen.getByText('המבחן זז'))
    await waitFor(() => expect(shown()).toBe(atDay))
  })
})
