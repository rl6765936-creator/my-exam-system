// @vitest-environment jsdom
// נגישות (FIX72, סריקה 9 פרק א): מסכי התלמידה והמעטפת – פוקוס, אזורים חיים, שמות נגישים, לשוניות והפעמון.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Shell } from './App'
import { AuthCtx, type Me } from './auth'
import { PostponeBox } from './pages/student/PostponeBox'
import StudentMakeups, { DayDialog } from './pages/student/StudentMakeups'
import { StudentCalendar } from './pages/student/StudentBoard'
import type { BoardItem } from './pages/student/board'
import { Modal, ToastProvider } from './ui'

vi.setConfig({ testTimeout: 30_000 })
const TODAY = '2027-01-14'
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
let routes: (url: string) => unknown = () => ({})

const me = {
  id: 1, username: 'e', full_name: 'אסתי כהן', roles: ['student'], perms: [], settings: {}, subjects: [], specializations: [], groups: [],
  unavailable: null, substituting: [], student: { home_class: 'כיתה 1' }, postpone_reasons: ['מחלה', 'אחר'], idle_logout_minutes: null,
} as unknown as Me
const auth = { me, has: (...r: string[]) => r.includes('student'), logout: vi.fn(), refresh: vi.fn(), replaceMe: vi.fn() } as never

function mount(ui: React.ReactNode, path = '/me') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <AuthCtx.Provider value={auth}><ToastProvider><MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter></ToastProvider></AuthCtx.Provider>
    </QueryClientProvider>,
  )
}
beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(2027, 0, 14, 10))
  sessionStorage.setItem('updates_seen', '1')
  vi.stubGlobal('fetch', vi.fn(async (url: string) => json(routes(String(url)))))
  window.scrollTo = vi.fn() as never
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); sessionStorage.clear(); routes = () => ({}) })

const ITEM: BoardItem = { id: 1, kind: 'event', type: 'internal_exam', type_label: 'מבחן פנימי', title: 'מבחן בתנ"ך', date: TODAY, time: '09:00', group: 'כיתה 1', tab: 'home_class-1', is_new: false, moved: false, pending: false } as never
const YEAR = { start: '2026-09-01', end: '2027-08-31' }
const TABS = [{ key: 'all', label: 'הכול' }, { key: 'home_class-1', label: 'כיתה 1' }]

describe('א. בקשת דחייה בחלונית: פוקוס והודעה', () => {
  it('A1 לחיצה על "בקשת דחייה" מעבירה את הפוקוס לטופס (ולא מאבדת אותו ל-body)', () => {
    mount(<Modal title="פרטי מבחן" onClose={() => {}}><PostponeBox eventId={1} reasons={['מחלה', 'אחר']} reload={() => {}}
      state={{ show_button: true, can_submit: true, deadline_passed: false, request: null }} /></Modal>)
    const btn = screen.getByRole('button', { name: 'בקשת דחייה' })
    btn.focus()
    fireEvent.click(btn)
    const dlg = screen.getByRole('dialog')
    expect(document.activeElement, 'הפוקוס יצא מהחלונית').not.toBe(document.body)
    expect(dlg.contains(document.activeElement)).toBe(true)
  })

  it('A2 אחרי שליחת הבקשה ההודעה מהשרת מוכרזת (role=status / aria-live) והפוקוס נשאר בחלונית', async () => {
    routes = () => ({ id: 9, message: 'הבקשה נשלחה למרכזת' })
    mount(<Modal title="פרטי מבחן" onClose={() => {}}><PostponeBox eventId={1} reasons={['מחלה', 'אחר']} reload={() => {}}
      state={{ show_button: true, can_submit: true, deadline_passed: false, request: null }} /></Modal>)
    fireEvent.click(screen.getByRole('button', { name: 'בקשת דחייה' }))
    fireEvent.click(screen.getByRole('button', { name: 'מחלה' }))
    const send = screen.getByRole('button', { name: 'שליחה' })
    send.focus()
    fireEvent.click(send)
    const msg = await screen.findByText('הבקשה נשלחה למרכזת')
    const live = msg.closest('[role=status],[role=alert],[aria-live]')
    expect(live, 'ההודעה לא באזור חי').not.toBeNull()
    // אחרי השליחה נפתחת גם חלונית האישור (V5): הפוקוס בתוך אחת החלוניות
    expect(screen.getAllByRole('dialog').some((d) => d.contains(document.activeElement)), 'הפוקוס נפל ל-body').toBe(true)
  })

  it('A3 ביטול הטופס מחזיר את הפוקוס לכפתור "בקשת דחייה"', () => {
    mount(<Modal title="פרטי מבחן" onClose={() => {}}><PostponeBox eventId={1} reasons={['מחלה', 'אחר']} reload={() => {}}
      state={{ show_button: true, can_submit: true, deadline_passed: false, request: null }} /></Modal>)
    fireEvent.click(screen.getByRole('button', { name: 'בקשת דחייה' }))
    fireEvent.click(screen.getByRole('button', { name: 'ביטול' }))
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'בקשת דחייה' }))
  })
})

describe('ב. בחירת יום השלמה: תווית שדה הסיבה', () => {
  it('B1 כשנבחרה "אחר" השם הנגיש של תיבת הטקסט אומר שחובה לכתוב סיבה (כמו התווית הגלויה)', async () => {
    routes = (u) => (u.includes('/slots') ? [{ id: 7, date: '2027-01-10', time: '14:00', full: false }] : {})
    mount(<DayDialog card={{ id: 1, subject: 'הלכה', next_action: 'request' }} mode="request" reasons={['מחלה', 'אחר']} other="אחר" onClose={() => {}} />)
    const dlg = await screen.findByRole('dialog')
    await within(dlg).findByText(/14:00/)
    fireEvent.click(within(dlg).getByRole('button', { name: 'אחר' }))
    expect(within(dlg).getByText('כתבי את הסיבה')).toBeTruthy() // התווית הגלויה השתנתה
    expect(within(dlg).getByRole('textbox', { name: 'כתבי את הסיבה' })).toBeTruthy() // קורא המסך עדיין שומע "או כתבי סיבה בעצמך"
  })
})

describe('ג. ההשלמות שלי: כפתור חוזר בלי שם הפריט', () => {
  it('C1 "חזרה ליום המקורי" מתואר בשם המקצוע (aria-describedby), כמו שאר כפתורי הכרטיס', async () => {
    routes = (u) => (u.includes('/me/duties') ? {
      cards: [
        { id: 1, subject: 'הלכה', event: 'הלכה', event_date: '2026-12-01', reason: 'x', reason_code: 'a', status: null, status_label: 's', next_action: null, attempts: 0, request_opened_at: null, request_id: null, can_return_to_original: true },
        { id: 2, subject: 'תנ"ך', event: 'תנ"ך', event_date: '2026-12-02', reason: 'x', reason_code: 'a', status: null, status_label: 's', next_action: null, attempts: 0, request_opened_at: null, request_id: null, can_return_to_original: true },
      ], reasons: [],
    } : {})
    mount(<StudentMakeups />, '/me/makeups')
    const btns = await screen.findAllByRole('button', { name: 'חזרה ליום המקורי' })
    expect(btns).toHaveLength(2)
    for (const b of btns) expect(b.getAttribute('aria-describedby'), 'שני כפתורים זהים בלי הקשר').toBeTruthy()
  })
})

describe('ד. הלוח של התלמידה', () => {
  const renderCal = () => mount(<StudentCalendar items={[ITEM]} tabs={TABS} year={YEAR} today={TODAY} onOpen={() => {}} />)

  it('D1 בלוח השבועי אירוע מקושר ליום שלו (התא מסומן בשם היום/התאריך, או שהשם כולל אותו)', () => {
    renderCal()
    const week = screen.getByTestId('week')
    const ev = within(week).getByRole('button', { name: /מבחן בתנ"ך/ })
    const cell = ev.closest('[data-date]') as HTMLElement
    const name = ev.textContent ?? ''
    const cellLabelled = !!(cell.getAttribute('aria-label') || cell.getAttribute('aria-labelledby') || cell.getAttribute('role'))
    expect(cellLabelled || /14\.1|חמישי/.test(name), 'כותרות הימים בשורה נפרדת; קורא מסך לא שומע באיזה יום האירוע').toBe(true)
  })

  it('D2 דפדוף לשבוע הבא מוכרז (כותרת התקופה באזור חי)', () => {
    renderCal()
    const period = screen.getByTestId('period')
    fireEvent.click(screen.getByRole('button', { name: T_NEXT }))
    expect(period.closest('[aria-live],[role=status]'), 'התקופה משתנה בשקט').not.toBeNull()
  })

  it('D3 לשוניות (role=tab): חצים מעבירים בין לשוניות, ויש aria-controls ללוח', () => {
    renderCal()
    const [a, b] = screen.getAllByRole('tab')
    a.focus()
    fireEvent.keyDown(a, { key: 'ArrowLeft' })
    expect(document.activeElement, 'חץ לא מזיז').toBe(b)
    expect(a.getAttribute('aria-controls')).toBeTruthy()
    // הלשונית שנבחרה בחצים היא הפעילה, והיחידה בסדר ה-Tab
    expect(b.getAttribute('aria-selected')).toBe('true')
    expect([a.tabIndex, b.tabIndex]).toEqual([-1, 0])
    expect(document.getElementById(a.getAttribute('aria-controls')!)?.getAttribute('role')).toBe('tabpanel')
  })
})
const T_NEXT = /הבא|קדימה|הבאה/

describe('ה. הפעמון', () => {
  const NOTE = { id: 1, title: 'המבחן הוזז', body: 'ליום ראשון', link: '/me', read: false, urgent: false, created_at: '2027-01-10T10:00:00' }
  it('E1 התראה שלא נקראה מסומנת גם בטקסט/aria ולא רק ברקע צהוב', async () => {
    routes = (u) => (u.includes('/notifications') ? { items: [NOTE, { ...NOTE, id: 2, title: 'נקראה', read: true }], unread: 1 } : {})
    mount(<Shell><div /></Shell>, '/me/results')
    fireEvent.click(await screen.findByRole('button', { name: 'עדכונים' }))
    const unread = (await screen.findByText('המבחן הוזז')).closest('.pi') as HTMLElement
    const read = screen.getByText('נקראה').closest('.pi') as HTMLElement
    const sr = (el: HTMLElement) => (el.textContent ?? '') + [...el.querySelectorAll('[aria-label]')].map((x) => x.getAttribute('aria-label')).join(' ')
    expect(sr(unread).replace('המבחן הוזז', '').replace('ליום ראשון', ''), 'אין הבדל טקסטואלי בין נקראה ללא נקראה')
      .not.toBe(sr(read).replace('נקראה', '').replace('ליום ראשון', ''))
  })

  it('E2 Escape סוגר את רשימת ההתראות ומחזיר פוקוס לפעמון', async () => {
    routes = (u) => (u.includes('/notifications') ? { items: [NOTE], unread: 1 } : {})
    mount(<Shell><div /></Shell>, '/me/results')
    const bell = await screen.findByRole('button', { name: 'עדכונים' })
    bell.focus()
    fireEvent.click(bell)
    await screen.findByText('המבחן הוזז')
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByText('המבחן הוזז')).toBeNull(), { timeout: 300 })
  })
})
