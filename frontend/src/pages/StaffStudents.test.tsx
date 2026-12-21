// @vitest-environment jsdom
// מסכי תלמידות, חובות והתנגשויות בעיצוב "תיבה נקייה" (STAFF-students): רשימה ופירוט, אריחים, ת"ז מוסתרת.
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import Students from './Students'
import Debts from './Debts'
import { ClashTable, type ImportClash } from './ImportClashes'

vi.setConfig({ testTimeout: 30_000 })
const auth = vi.hoisted(() => ({ current: {} as any }))
vi.mock('../auth', () => ({ useAuth: () => auth.current }))

const json = (b: unknown) => new Response(JSON.stringify(b), { status: 200, headers: { 'content-type': 'application/json' } })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const wrap = (el: React.ReactNode) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <ToastProvider><MemoryRouter>{el}</MemoryRouter></ToastProvider>
  </QueryClientProvider>,
)

const STUDENTS = [
  { id: 1, full_name: 'רחל לוי', first_name: 'רחל', last_name: 'לוי', national_id: '123456782', status: 'active', home_class: 'כיתה א', home_class_id: 1, specializations: [{ id: 3, name: 'מחשבים' }], phone: '050-1111111', email: 'r@example.com', graduation_year: 2027 },
  { id: 2, full_name: 'דינה כהן', first_name: 'דינה', last_name: 'כהן', national_id: '300000015', status: 'graduate', home_class: 'כיתה ב', home_class_id: 2, specializations: [], phone: '050-2222222', email: null, graduation_year: 2026 },
]

describe('תלמידות: רשימה ופירוט', () => {
  it('רשימה בלשוניות, כפתור פרטים פותח פירוט, ות"ז מוסתרת', async () => {
    auth.current = { me: { id: 9 }, has: () => true }
    vi.stubGlobal('fetch', vi.fn(async (u: string) => json(String(u).includes('/basedata') ? { home_classes: [], specializations: [] } : STUDENTS)))
    wrap(<Students />)
    expect(await screen.findByText('רחל לוי')).toBeTruthy()
    expect(screen.getByRole('tab', { name: /כל התלמידות/ })).toBeTruthy()
    fireEvent.click(screen.getByTestId('stu-item-1'))
    expect(await screen.findByText('050-1111111')).toBeTruthy()
    expect(screen.queryByText('123456782')).toBeNull()
    // לתלמידה פעילה יש איפוס סיסמה; לבוגרת אין
    expect(screen.queryByRole('button', { name: T.auth.resetStudent })).toBeTruthy()
    cleanup()
    wrap(<Students />)
    fireEvent.click(await screen.findByTestId('stu-item-2'))
    expect(await screen.findByRole('button', { name: T.students.edit })).toBeTruthy()
    expect(screen.queryByRole('button', { name: T.auth.resetStudent })).toBeNull()
  })

  it('בלי תוצאות: רשימה ריקה והודעה', async () => {
    auth.current = { me: { id: 9 }, has: () => true }
    vi.stubGlobal('fetch', vi.fn(async (u: string) => json(String(u).includes('/basedata') ? { home_classes: [] } : [])))
    wrap(<Students />)
    expect(await screen.findByText(T.students.empty)).toBeTruthy()
  })
})

describe('חובות: אריחים', () => {
  it('סופרים חובות בלי בקשה ועם בקשה בטיפול', async () => {
    auth.current = { me: { id: 9, subjects: [] }, has: (...r: string[]) => r.includes('secretary') }
    const base = { student_id: 1, national_id: '123456782', home_class: 'א', student_status: 'active', event_id: 7, event: 'מבחן', event_date: '2099-03-03', subject: null, reason_label: 'נעדרה', status: 'open', status_label: 'פתוחה', close_reason: null, can_close: false }
    const rows = [
      { ...base, id: 1, student: 'רחל לוי', active_request: null },
      { ...base, id: 2, student: 'דינה כהן', active_request: { id: 5, status: 'pending', status_label: 'ממתינה', slot: null, attempt: 1 } },
      { ...base, id: 3, student: 'חנה גרין', active_request: null },
    ]
    vi.stubGlobal('fetch', vi.fn(async (u: string) => json(String(u).includes('/basedata') ? { subjects: [] } : rows)))
    wrap(<Debts />)
    await screen.findByText('רחל לוי')
    expect(screen.getByTestId('tile-debts-total').textContent).toContain('3')
    expect(screen.getByTestId('tile-debts-norequest').textContent).toContain('2')
    expect(screen.getByTestId('tile-debts-inprogress').textContent).toContain('1')
  })
})

describe('התנגשויות מהלוח המיובא', () => {
  const clash = (over: Partial<ImportClash> = {}): ImportClash => ({
    id: 1, import_id: 3, resolved: false, subkind_label: 'אותה קבוצה', students: 4, event_id: 7, event: 'מבחן תנ"ך', event_date: '2099-03-03', group: 'כיתה א',
    owner: 'מרים', other_id: 8, other: 'מבחן חשבון', other_date: '2099-03-03', other_group: 'כיתה א', other_owner: 'שרה', ...over,
  })
  it('"השאר כך" רק להתנגשות שלא טופלה', () => {
    const onKeep = vi.fn()
    render(<MemoryRouter><ClashTable items={[clash(), clash({ id: 2, resolved: true })]} onKeep={onKeep} /></MemoryRouter>)
    const btns = screen.getAllByRole('button', { name: T.importClashes.keep })
    expect(btns).toHaveLength(1)
    fireEvent.click(btns[0])
    expect(onKeep).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }))
    expect(screen.getByText(T.importClashes.resolved)).toBeTruthy()
  })
})
