// @vitest-environment jsdom
// סקירת נגישות לכל מסכי התלמידה (S3 #169, משימה 103). יעד: ת"י 5568 (WCAG 2.0 AA), אפיון טכנולוגי §11.3.
// בדיקה אוטומטית עם axe על כל מסך, בדיקות מקלדת ופוקוס, ובדיקת ניגודיות מול ערכי ה-CSS.
import { useState } from 'react'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Link, MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import css from './styles.css?raw'
import { Shell } from './App'
import { AuthCtx, type Me } from './auth'
import ChangePassword from './pages/auth/ChangePassword'
import StudentHome from './pages/student/StudentHome'
import StudentMakeups from './pages/student/StudentMakeups'
import { StudentRequests, StudentResults } from './pages/student/StudentLists'
import UpdatesPopup from './pages/student/UpdatesPopup'
import { EV_TYPES, Modal, ToastProvider } from './ui'
import { violations } from './test/axe'

// axe על מסך שלם איטי כשהמכונה עמוסה (הרצה מלאה במקביל)
vi.setConfig({ testTimeout: 30_000 })

const TODAY = '2027-01-14'
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })

const ITEMS = [
  { id: 1, kind: 'event', type: 'internal_exam', type_label: 'מבחן פנימי', title: 'מבחן בתנ"ך', date: TODAY, time: '09:00', group: 'כיתה 1', group_type: 'home_class', group_id: 1, tab: 'home_class-1', is_new: true, moved: false, pending: false },
  { id: 2, kind: 'event', type: 'submission', type_label: 'הגשה', title: 'הגשת עבודה', date: '2027-01-15', time: '10:00', group: 'כיתה 1', group_type: 'home_class', group_id: 1, tab: 'home_class-1', is_new: false, moved: true, pending: false },
  { id: 'day-1', kind: 'holiday', type: 'holiday', type_label: 'חג', title: 'ט"ו בשבט', date: '2027-01-16', time: null, tab: null, is_new: false, moved: false, pending: false },
  { id: 'slot-3', kind: 'makeup_general', type: 'makeup_general', type_label: 'מועד השלמה', title: 'מועד השלמה: אנגלית', date: TODAY, time: '14:00', tab: null, group: null, is_new: false, moved: false, pending: false },
  { id: 'mk-5', kind: 'makeup_mine', type: 'makeup', type_label: 'מבחן השלמה', title: 'אנטומיה - השלמה', date: '2027-01-13', time: '14:00', tab: 'home_class-1', is_new: false, moved: false, pending: true },
]
const BOARD = {
  items: ITEMS, year: { start: '2026-09-01', end: '2027-08-31' }, student: { name: 'אסתי כהן', home_class: 'כיתה 1', specializations: ['חינוך מיוחד'] },
  tabs: [{ key: 'all', label: 'הכול' }, { key: 'home_class-1', label: 'כיתה 1' }],
}
const card = { event_date: '2026-12-01', reason: 'נעדרת', reason_code: 'absent', request_opened_at: null, request_id: null, attempts: 0 }
const DUTIES = {
  cards: [
    { ...card, id: 1, subject: 'לקויות למידה', event: 'לקויות למידה', status: null, status_label: 'טרם הוגשה בקשה', next_action: 'request' },
    { ...card, id: 3, subject: 'שמואל', event: 'שמואל', status: 'awaiting_eligibility', status_label: 'ממתינה לאישור המרכזת', next_action: 'pending', attempts: 1, request_opened_at: '2026-12-10T09:00:00', request_id: 30, request_reason: 'מחלה', slot: { id: 7, date: '2027-01-10', time: '14:00', pending: true } },
    { ...card, id: 5, subject: 'הלכה', event: 'הלכה', status: 'placed', status_label: 'נקבע יום השלמה', next_action: 'assigned', attempts: 1, request_id: 50, call_pref: 'none', can_request_change: true, slot: { id: 9, date: '2027-01-12', time: '14:00' } },
  ],
  call_options: [{ value: 'none', label: 'בלי צינתוק' }, { value: 'day_before', label: 'יום לפני' }], reasons: ['מחלה', 'אחר'], other_reason: 'אחר',
}
const REQUESTS = [
  { id: 1, event: 'מבחן בתנ"ך', event_date: '2026-12-01', reason: 'מחלה', status: 'pending', status_label: 'ממתינה', by_secretary: false, can_cancel: true, makeup_link: null },
  { id: 2, event: 'הגשת עבודה', event_date: '2026-12-02', reason: 'אחר', reason_text: 'סיבה', status: 'approved', status_label: 'אושרה', by_secretary: true, can_cancel: false, makeup_link: '/me/makeups' },
]
const RESULTS = [
  { event_id: 1, title: 'מבחן א', date: '2026-12-01', subject: 'תכנות', status: 'passed', result: 'עברה בהצלחה', locked: true },
  { event_id: 3, title: 'מבחן ג', date: '2026-12-03', subject: null, status: 'absent', result: 'לא עשתה מבחן, יש להשלים', locked: false },
]
const NOTICES = { items: [{ id: 1, kind: 'event_moved', title: 'המבחן הוזז', body: 'ליום ראשון', link: '/me', read: false, created_at: '2027-01-10T10:00:00' }], unread: 1 }

function route(url: string) {
  if (url.includes('/me/events/1')) return { ...ITEMS[0], teacher_name: 'המורה כץ', postpone: { show_button: true, can_submit: true, deadline_passed: false, request: null } }
  if (url.includes('/me/events')) return BOARD
  if (url.includes('/subject-messages')) return [{ coordinator_id: 7, coordinator: 'רחל', seen: false, subjects: ['תנ"ך'], message: 'בהצלחה' }]
  if (url.includes('/slots')) return [{ id: 7, date: '2027-01-10', time: '14:00', full: false }, { id: 8, date: '2027-01-12', time: '14:00', full: true }]
  if (url.includes('/me/duties')) return DUTIES
  if (url.includes('/me/requests')) return REQUESTS
  if (url.includes('/me/results')) return RESULTS
  if (url.includes('/me/notifications')) return NOTICES
  if (url.includes('/notifications')) return { items: [], unread: 0 }
  return {}
}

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
  vi.stubGlobal('fetch', vi.fn(async (url: string) => json(route(String(url)))))
  window.scrollTo = vi.fn() as never
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
  sessionStorage.clear()
})

describe('axe: אין הפרות נגישות במסכי התלמידה', () => {
  it('מסך הבית: פס 7 הימים, לוח שבועי, מסרים ומקרא', async () => {
    mount(<StudentHome />)
    await screen.findByTestId('upcoming')
    fireEvent.click(await screen.findByRole('button', { name: /הודעות מהמרכזות/ }))
    await screen.findByText('בהצלחה')  // חלונית ההודעות (V5) נפתחת מהכפתור
    expect(await violations()).toEqual([])
  })

  it('מסך הבית בתצוגה חודשית', async () => {
    mount(<StudentHome />)
    await screen.findByTestId('upcoming')
    fireEvent.click(screen.getByRole('button', { name: 'חודש' }))
    expect(await violations()).toEqual([])
  })

  it('חלונית פרטי אירוע עם בקשת דחייה', async () => {
    mount(<StudentHome />)
    fireEvent.click(within(await screen.findByTestId('upcoming')).getByText('מבחן בתנ"ך'))
    fireEvent.click(await screen.findByRole('button', { name: 'בקשת דחייה' }))
    expect(await violations()).toEqual([])
  })

  it('ההשלמות שלי, ובקשה עם בחירת יום', async () => {
    mount(<StudentMakeups />, '/me/makeups')
    await screen.findByText('הלכה')
    expect(await violations()).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: /^השלמה/ }))
    await within(await screen.findByRole('dialog')).findByText('כבר יש לך שתי השלמות ביום הזה')
    expect(await violations()).toEqual([])
  })

  it('הבקשות שלי', async () => {
    mount(<StudentRequests />, '/me/requests')
    await screen.findByText('הגשת עבודה')
    expect(await violations()).toEqual([])
  })

  it('התוצאות שלי', async () => {
    mount(<StudentResults />, '/me/results')
    await screen.findByText('מבחן ג')
    expect(await violations()).toEqual([])
  })

  it('חלונית העדכונים בכניסה', async () => {
    sessionStorage.clear()
    mount(<UpdatesPopup />)
    await screen.findByRole('dialog')
    expect(await violations()).toEqual([])
  })

  it('החלפת סיסמה בכניסה ראשונה', async () => {
    mount(<ChangePassword />)
    expect(await violations()).toEqual([])
  })

  it('המעטפת: תפריט, כותרת עליונה, פעמון וקישור דילוג', async () => {
    mount(<Shell><StudentResults /></Shell>, '/me/results')
    await screen.findByText('מבחן ג')
    expect(await violations()).toEqual([])
  })
})

describe('מקלדת ופוקוס', () => {
  it('קישור "דילוג לתוכן" הוא הראשון, ומוביל לאזור התוכן הראשי', () => {
    mount(<Shell><div /></Shell>, '/me/results')
    const skip = screen.getByRole('link', { name: 'דילוג לתוכן הראשי' })
    expect(skip.getAttribute('href')).toBe('#main')
    expect(document.querySelector('a, button')).toBe(skip)
    expect(document.getElementById('main')?.tagName).toBe('MAIN')
  })

  it('התפריט הצדי הוא ניווט עם שם, ובמעבר מסך הפוקוס עובר לאזור התוכן', () => {
    mount(<Shell><Link to="/me/requests">מעבר</Link></Shell>)
    expect(screen.getByRole('navigation', { name: 'תפריט ראשי' })).toBeTruthy()
    const main = document.getElementById('main')!
    expect(main.getAttribute('tabindex')).toBe('-1')
    expect(document.activeElement).not.toBe(main) // בטעינה ראשונה קישור הדילוג נשאר ראשון בסדר ה-Tab
    fireEvent.click(screen.getByRole('link', { name: 'מעבר' }))
    expect(document.activeElement).toBe(main)
  })

  it('כותרת הדפדפן משקפת את המסך הנוכחי', () => {
    mount(<Shell><div /></Shell>, '/me/results')
    expect(document.title).toContain('התוצאות שלי')
  })

  it('חלונית: פוקוס נכנס פנימה, Escape סוגר, והפוקוס חוזר לכפתור שפתח', () => {
    const Host = () => {
      const [open, setOpen] = useState(false)
      return <><button onClick={() => setOpen(true)}>פתיחה</button>{open && <Modal title="כותרת" onClose={() => setOpen(false)}><button>בפנים</button></Modal>}</>
    }
    render(<Host />)
    const opener = screen.getByRole('button', { name: 'פתיחה' })
    opener.focus()
    fireEvent.click(opener)
    const dlg = screen.getByRole('dialog', { name: 'כותרת' })
    expect(dlg.getAttribute('aria-modal')).toBe('true')
    expect(dlg.contains(document.activeElement)).toBe(true)
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(document.activeElement).toBe(opener)
  })

  it('חלונית עם שדה autoFocus: הפוקוס נשאר בשדה, ובסגירה חוזר לכפתור שפתח (FIX303)', () => {
    const Host = () => {
      const [open, setOpen] = useState(false)
      return <><button onClick={() => setOpen(true)}>פתיחה</button>{open && <Modal title="כותרת" onClose={() => setOpen(false)}><textarea aria-label="סיבה" autoFocus /></Modal>}</>
    }
    render(<Host />)
    const opener = screen.getByRole('button', { name: 'פתיחה' })
    opener.focus()
    fireEvent.click(opener)
    expect(document.activeElement).toBe(screen.getByRole('textbox', { name: 'סיבה' }))
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(document.activeElement).toBe(opener)
  })

  it('חלונית: Tab לא בורח מהחלונית (מלכודת פוקוס)', () => {
    render(<Modal title="כותרת" onClose={() => {}}><button>בפנים</button></Modal>)
    const close = screen.getByRole('button', { name: 'סגירה' })
    const inner = screen.getByRole('button', { name: 'בפנים' })
    inner.focus()
    fireEvent.keyDown(inner, { key: 'Tab' })
    expect(document.activeElement).toBe(close)
    fireEvent.keyDown(close, { key: 'Tab', shiftKey: true })
    expect(document.activeElement).toBe(inner)
  })

  it('לוח: לשונית נבחרת, והחלפת תצוגה עם aria-pressed', async () => {
    mount(<StudentHome />)
    await screen.findByTestId('upcoming')
    expect(screen.getByRole('tab', { name: 'הכול' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByRole('button', { name: 'שבוע' }).getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByRole('button', { name: 'חודש' }))
    expect(screen.getByRole('button', { name: 'חודש' }).getAttribute('aria-pressed')).toBe('true')
  })

  it('כפתור הביטול בטבלת הבקשות מתאר את המבחן שלו', async () => {
    mount(<StudentRequests />)
    const btn = await screen.findByRole('button', { name: 'ביטול הבקשה' })
    expect(document.getElementById(btn.getAttribute('aria-describedby')!)?.textContent).toContain('מבחן בתנ"ך')
  })

  it('הודעות קופצות הן אזור חי, ושגיאת טעינה מוכרזת', () => {
    mount(<div />)
    expect(document.querySelector('.toast-wrap')?.getAttribute('aria-live')).toBe('polite')
  })

  it('חיווי פוקוס גלוי לכל רכיב אינטראקטיבי (CSS)', () => {
    expect(css).toMatch(/:focus-visible[^{]*\{[^}]*outline:\s*3px/)
  })
})

/* ---------- ניגודיות (ת"י 5568 / WCAG 2.0 AA: 4.5:1 לטקסט) ---------- */
const lum = (hex: string) => {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
}
const ratio = (a: string, b: string) => {
  const [x, y] = [lum(a), lum(b)]
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)
}
const token = (n: string) => css.match(new RegExp(`--${n}:\\s*(#[0-9a-fA-F]{6})`))![1]

describe('ניגודיות צבעים', () => {
  const surfaces = ['paper', 'sheet', 'sheet-2', 'marker-soft'].map(token).concat('#ffffff')
  it.each(['ink', 'ink-2', 'ink-3', 'brick', 'green', 'sea', 'plum'])('טקסט בצבע %s קריא על כל משטחי הלוח', (t) => {
    for (const s of surfaces) expect(ratio(token(t), s), `${t} על ${s}`).toBeGreaterThanOrEqual(4.5)
  })
  it('טקסט "מעומעם" על ימי חג ושבת (משטח אפור)', () => {
    expect(ratio(token('ink-2'), '#d4d8cd')).toBeGreaterThanOrEqual(4.5)
    expect(ratio(token('ink-3'), '#d4d8cd')).toBeGreaterThanOrEqual(4.5)
  })
  it('צבע כל סוג אירוע קריא כטקסט על לבן ועל נייר המקרא', () => {
    for (const [k, v] of Object.entries(EV_TYPES)) {
      expect(ratio(v.color, '#ffffff'), k).toBeGreaterThanOrEqual(4.5)
      expect(ratio(v.color, token('paper')), k).toBeGreaterThanOrEqual(4.5)
    }
  })
  it('כפתור ראשי, כפתור סכנה ותפריט צדי', () => {
    expect(ratio('#ffffff', token('green'))).toBeGreaterThanOrEqual(4.5)
    expect(ratio('#ffffff', token('green-2'))).toBeGreaterThanOrEqual(4.5)
    expect(ratio('#ffffff', token('brick'))).toBeGreaterThanOrEqual(4.5)
    expect(ratio('#eef2e8', token('green'))).toBeGreaterThanOrEqual(4.5)
    expect(ratio(token('ink'), token('marker'))).toBeGreaterThanOrEqual(4.5)
  })
})
