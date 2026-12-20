// @vitest-environment jsdom
// נגישות מסכי הצוות (FIX73, #362): תוויות, מקלדת, שמות נגישים וכותרת הדפדפן.
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import axe from 'axe-core'
import { ROUTE_ROLES } from './access'
import { Shell } from './App'
import Admin from './pages/Admin'
import Board, { EvChip } from './pages/Board'
import { MiniBoard } from './pages/CoordinatorHome'
import Debts from './pages/Debts'
import EventPage from './pages/EventPage'
import Graduates from './pages/Graduates'
import MyEvents from './pages/MyEvents'
import { OldDebts } from './pages/Reports'
import { staffTitle } from './staffTitles'
import { ToastProvider } from './ui'

vi.setConfig({ testTimeout: 30_000 })
const auth = vi.hoisted(() => ({ current: {} as any }))
vi.mock('./auth', () => ({ useAuth: () => auth.current }))

const json = (b: unknown) => new Response(JSON.stringify(b), { status: 200, headers: { 'content-type': 'application/json' } })
const stub = (f: (u: string) => unknown) => vi.stubGlobal('fetch', vi.fn(async (u: string) => json(f(String(u)))))
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const SEC = {
  me: { id: 9, full_name: 'שרה', settings: {}, subjects: [], specializations: [], groups: [], unavailable: null, substituting: [], idle_logout_minutes: null },
  has: (...r: string[]) => r.includes('secretary'), logout: vi.fn(), refresh: vi.fn(),
}
const COORD = { ...SEC, me: { ...SEC.me, id: 5, full_name: 'מרים', settings: { board_view: 'week' } }, has: (...r: string[]) => r.includes('coordinator') }

function mount(el: React.ReactNode, path: string, pattern = path.split('?')[0]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}><ToastProvider>
      <MemoryRouter initialEntries={[path]}><Routes><Route path={pattern} element={el} /><Route path="*" element={<div>אחר</div>} /></Routes></MemoryRouter>
    </ToastProvider></QueryClientProvider>,
  )
}
async function axeIds(ids: string[]) {
  const r = await axe.run(document.body, { runOnly: { type: 'rule', values: ids } })
  return r.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html.slice(0, 90)).join(' | ')}`)
}
/** שדה בלי תווית אמיתית: לא בתוך <label>, בלי aria-label/labelledby (placeholder אינו תווית) */
const unlabeled = () => [...document.querySelectorAll<HTMLInputElement>('input:not([type=hidden]), select, textarea')]
  .filter((e) => !e.labels?.length && !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby'))
  .map((e) => `${e.tagName.toLowerCase()}[${e.getAttribute('type') ?? ''}] ${e.getAttribute('placeholder') ?? ''}`)

const BASE = { home_classes: [{ id: 1, name: 'כיתה א' }], specializations: [{ id: 3, name: 'חינוך מיוחד', color: '#2f7d6d' }], subjects: [{ id: 1, name: 'תנ"ך', specialization_id: 3, coordinator: 'מרים', coordinator_id: 5 }], coordinators: [] }

describe('ו. שדות בלי תווית במסכי הצוות', () => {
  it('F1 דוח חובות ישנים: שתי רשימות הסינון בלי שם', async () => {
    auth.current = SEC
    stub((u) => (u.includes('/basedata') ? BASE : { months: 6, rows: [] }))
    mount(<OldDebts />, '/reports/old-debts')
    await screen.findByText('כיתה א')
    expect(await axeIds(['select-name'])).toEqual([])
  })

  it('F2 חובות: סינון מקצוע וחיפוש (placeholder בלבד)', async () => {
    auth.current = SEC
    stub((u) => (u.includes('/basedata') ? BASE : []))
    mount(<Debts />, '/debts')
    await screen.findByText('תנ"ך')
    expect(unlabeled()).toEqual([])
  })

  it('F3 בוגרות, מעבר: תיבת "סמני הכול" ותיבת כל שורה בלי שם', async () => {
    auth.current = SEC
    stub((u) => (u.includes('/suggested') ? [{ id: 1, full_name: 'רחל לוי', home_class: 'יב', graduation_year: 2026, remaining: 1 }] : []))
    mount(<Graduates />, '/secretary/graduates')
    fireEvent.click(await screen.findByRole('button', { name: 'מעבר לבוגרות' }))
    await screen.findByText('רחל לוי')
    expect(await axeIds(['label'])).toEqual([])
  })

  it('F4 ניהול: מקצוע חדש / התמחות חדשה – שם, התמחות וצבע בלי תווית', async () => {
    auth.current = SEC
    stub((u) => (u.includes('/basedata') ? BASE : []))
    mount(<Admin />, '/admin')
    fireEvent.click(await screen.findByRole('button', { name: /מקצועות/ }))
    const a = unlabeled()
    fireEvent.click(screen.getByRole('button', { name: /התמחויות/ }))
    expect([...a, ...unlabeled()]).toEqual([])
  })

  it('F5 אירוע, לשונית תלמידות: תיבת הסרה בכל שורה בלי שם, וכותרת עמודה ריקה', async () => {
    auth.current = COORD
    const EVENT = {
      id: 7, type: 'internal_exam', type_label: 'מבחן פנימי', title: 'מבחן בדיקה', subject_id: 1, subject: 'תנ"ך', group_type: 'home_class', group_id: 1, group: 'כיתה א',
      date: '2099-03-03', time: '09:00', students_count: 1, blocked_before: 0, blocked_after: 0, fixed: false, status: 'published', status_label: 'פורסם',
      owner: { id: 5, name: 'מרים', phone: null }, full: true, can_manage: true, moved: false, source: 'manual', partial_class: false, prep_start: null,
      duration_minutes: 60, teacher_name: '', description: '', internal_notes: '', postponable: false, allow_advance: false, typed_by: null, needs_attention: null,
      list_status: 'none', files: [], requests: [], notes: [],
      participants: [{ student_id: 1, name: 'רחל לוי', national_id: '123456789', home_class: 'כיתה א', manually_excluded: false, origin: 'auto' }],
    }
    stub(() => EVENT)
    mount(<EventPage />, '/events/7?tab=students', '/events/:id')
    await screen.findByText('רחל לוי')
    expect(await axeIds(['label', 'empty-table-header'])).toEqual([])
  })
})

describe('ז. מקלדת במסכי הצוות', () => {
  it('G1 האירועים שלי: אפשר לפתוח אירוע מהמקלדת (קישור/כפתור בשורה)', async () => {
    auth.current = COORD
    stub(() => [{ id: 7, title: 'מבחן בלקויות למידה', type: 'internal_exam', date: '2027-03-10', time: '09:00', group: 'חינוך מיוחד', students_count: 12, status: 'published', status_label: 'מפורסם', list_status: 'none' }])
    mount(<MyEvents />, '/coordinator/events')
    const cell = await screen.findByText('מבחן בלקויות למידה')
    const row = cell.closest('tr')!
    expect(row.querySelector('a[href], button, [tabindex="0"]'), 'השורה נפתחת רק בעכבר').not.toBeNull()
    expect(screen.getByRole('link', { name: 'מבחן בלקויות למידה' }).getAttribute('href')).toBe('/events/7')
  })

  it('G2 הלוח המרכזי: מועד השלמה בלוח ניתן להפעלה במקלדת', async () => {
    auth.current = COORD
    const DAY = '2027-03-08'
    stub((u) => (u.includes('/basedata') ? BASE : { events: [], makeup_sessions: [{ id: 4, date: DAY, time: '14:00', status: 'published', subjects: ['אנגלית'], students: 3 }], holidays: [], load: {} }))
    mount(<Board />, `/board?date=${DAY}`, '/board')
    const chip = (await screen.findAllByTitle(/אנגלית/))[0] as HTMLElement
    const focusable = chip.matches('a[href], button') || chip.tabIndex >= 0
    expect(focusable, 'div עם onClick בלבד').toBe(true)
    expect(chip.getAttribute('aria-label')).toMatch(/אנגלית/)
  })
})

describe('ז2. מקלדת במסך הבית', () => {
  it('מועד השלמה במסך הבית הוא כפתור שפותח את המועד', async () => {
    const days = [{ date: '2027-03-08', school_day: true, holiday: null, blocked: false, level: 0, events: [], makeup_slots: [{ id: 4, time: '14:00', count: 3 }] }]
    render(<MemoryRouter initialEntries={['/home']}><Routes><Route path="/home" element={<MiniBoard days={days as never} />} /><Route path="/slots/4" element={<div>מסך המועד</div>} /></Routes></MemoryRouter>)
    fireEvent.click(screen.getByRole('button', { name: /14:00/ }))
    await screen.findByText('מסך המועד')
  })
})

describe('ח. מצב אירוע בלוח הצוות', () => {
  it('H1 אירוע מבוטל / טיוטה מוכרז בשם הנגיש (לא רק קו חוצה או מסגרת מקווקוות)', () => {
    const e = { id: 1, type: 'internal_exam', title: 'מבחן', time: '09:00', students_count: 3, status: 'cancelled', status_label: 'בוטל', owner: { name: 'מרים' }, moved: true } as never
    render(<EvChip e={e} onClick={() => {}} />)
    const name = screen.getByRole('button').getAttribute('aria-label') ?? ''
    expect(name).toMatch(/בוטל/)
    expect(name).toMatch(/הוזז/)
  })
})

describe('ט. כותרת הדפדפן במסכי הצוות', () => {
  it('I1 כותרת הדפדפן משתנה לפי המסך גם אצל הצוות', () => {
    auth.current = SEC
    stub(() => ({ items: [], unread: 0 }))
    const qc = new QueryClient()
    render(<QueryClientProvider client={qc}><ToastProvider><MemoryRouter initialEntries={['/debts']}><Shell><div /></Shell></MemoryRouter></ToastProvider></QueryClientProvider>)
    window.scrollTo = vi.fn() as never
    expect(document.title).not.toBe('לוח מבחנים')
    expect(document.title).toMatch(/חובות/)
  })

  it('לכל מסך צוות ב-ROUTE_ROLES יש כותרת, וגם למסך של פריט בודד', () => {
    const staff = Object.entries(ROUTE_ROLES).filter(([, roles]) => !roles.includes('student')).map(([p]) => p)
    expect(staff.filter((p) => !staffTitle(p.replace(':id', '7')))).toEqual([])
    expect(staffTitle('/events/new')).toBe('אירוע חדש')
    expect(staffTitle('/events/7')).toBe('אירוע')
    expect(staffTitle('/events/7/edit')).toBe('עריכת אירוע')
  })
})

