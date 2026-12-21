// @vitest-environment jsdom
// U7 (#446): גרירת אירוע בלוח ליום אחר – צבע היום בזמן הגרירה, חלונית האישור, אותו מסלול של שינוי תאריך,
// אירוע שאסור להזיז, וחלופה במקלדת (Alt+חץ ו-Enter).
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Board from './Board'
import { keyStep, verdictOf } from '../boardDrag'

const auth = vi.hoisted(() => ({ current: {} as any }))
vi.mock('../auth', () => ({ useAuth: () => auth.current }))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const COORD = { me: { id: 5, full_name: 'מרים', settings: { board_view: 'week' } }, has: (...r: string[]) => r.includes('coordinator') }

const DAY = '2027-03-08' // יום שני. השבוע: 07.03–13.03, פורים ב-10.03, שבת ב-13.03
const FREE = '2027-03-09'
const CLASH = '2027-03-11'
const RULE = '2027-03-12'
const base = {
  type: 'internal_exam', type_label: 'מבחן פנימי', subject: null, date: DAY, time: '09:00',
  duration_minutes: 90, group_type: 'specialization', group_id: 3, group: 'חינוך מיוחד', color: null, status: 'published',
  status_label: 'מפורסם', students_count: 12, partial_class: false, owner: { id: 5, name: 'מרים' }, moved: false, fixed: false,
  blocked_before: 0, blocked_after: 0,
}
const MINE = { ...base, id: 7, title: 'מבחן שלי', can_move: true }
const OTHER = { ...base, id: 8, title: 'מבחן של חנה', owner: { id: 6, name: 'חנה' }, can_move: false }
const BOARD = {
  events: [MINE, OTHER], makeup_sessions: [],
  holidays: [{ date: '2027-03-10', name: 'פורים', type: 'holiday' }], load: {},
}
const BASE = { home_classes: [], specializations: [], subjects: [], coordinators: [] }
const json = (b: unknown) => Promise.resolve(new Response(JSON.stringify(b), { status: 200, headers: { 'content-type': 'application/json' } }))

function preview(date: string) {
  if (date === CLASH) {
    return {
      students: 12, adjacent: [], rule_error: null, has_clash: true, needs_request: true, needs_approval_from: ['חנה'],
      findings: [{ kind: 'clash', subkind: 'same_day', subkind_label: 'באותו יום', event_id: 8, title: 'מבחן של חנה', date, group: 'חינוך מיוחד', count: 3, my_student_names: [], approver_name: 'חנה' }],
      alternatives: [], chains: [], kodesh_makeups: [],
    }
  }
  if (date === RULE) return { students: 12, adjacent: [], rule_error: 'יום חסום', findings: [], has_clash: false }
  return { students: 12, adjacent: [], rule_error: null, has_clash: false, needs_request: false, needs_approval_from: [], findings: [], alternatives: [], chains: [], kodesh_makeups: [] }
}

function renderBoard() {
  auth.current = COORD
  const f = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
    const u = String(url)
    if (u.includes('/basedata')) return json(BASE)
    if (u.includes('/change-date/preview')) return json(preview(JSON.parse(String(init?.body)).date))
    if (u.includes('/change-date')) return json({ saved: true, status: 'published' })
    return json(BOARD)
  })
  vi.stubGlobal('fetch', f)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const r = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/board?date=${DAY}`]}>
        <Routes><Route path="/board" element={<Board />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { f, container: r.container }
}

const calls = (f: ReturnType<typeof vi.fn>, part: string) => f.mock.calls.filter(([u]) => String(u).includes(part))
const previews = (f: ReturnType<typeof vi.fn>) => calls(f, '/change-date/preview').map(([, i]) => JSON.parse(String(i.body)).date)
const cell = (c: HTMLElement, d: string) => c.querySelector(`[data-day="${d}"]`) as HTMLElement
const chip = (title: string) => screen.getByText(title).closest('[data-can-move]') as HTMLElement
const dt = () => ({ setData: vi.fn(), effectAllowed: '', dropEffect: '' })

describe('גרירת אירוע בלוח', () => {
  it('הכרעה לפי הבדיקה היבשה, וכיווני המקלדת בימין-לשמאל', () => {
    expect(verdictOf(undefined)).toBe('checking')
    expect(verdictOf({ rule_error: 'x' })).toBe('bad')
    expect(verdictOf({ has_clash: true })).toBe('warn')
    expect(verdictOf({ needs_request: true })).toBe('warn')
    expect(verdictOf({ has_clash: false })).toBe('ok')
    expect([keyStep('ArrowLeft'), keyStep('ArrowRight'), keyStep('ArrowDown'), keyStep('ArrowUp'), keyStep('a')]).toEqual([1, -1, 7, -7, 0])
  })

  it('בזמן הגרירה היום מסומן: ירוק פנוי, כתום התנגשות, אדום חג/שבת/יום חסום. כל יום נבדק פעם אחת', async () => {
    const { f, container } = renderBoard()
    await screen.findByText('מבחן שלי')
    expect(chip('מבחן שלי').getAttribute('data-can-move')).toBe('true')
    fireEvent.dragStart(chip('מבחן שלי'), { dataTransfer: dt() })

    fireEvent.dragOver(cell(container, FREE), { dataTransfer: dt() })
    await waitFor(() => expect(cell(container, FREE).getAttribute('data-drop')).toBe('ok'))
    fireEvent.dragOver(cell(container, CLASH), { dataTransfer: dt() })
    await waitFor(() => expect(cell(container, CLASH).getAttribute('data-drop')).toBe('warn'))
    expect(cell(container, FREE).getAttribute('data-drop')).toBeNull()
    fireEvent.dragOver(cell(container, RULE), { dataTransfer: dt() })
    await waitFor(() => expect(cell(container, RULE).getAttribute('data-drop')).toBe('bad'))
    fireEvent.dragOver(cell(container, '2027-03-10'), { dataTransfer: dt() }) // פורים
    expect(cell(container, '2027-03-10').getAttribute('data-drop')).toBe('bad')
    fireEvent.dragOver(cell(container, '2027-03-13'), { dataTransfer: dt() }) // שבת
    expect(cell(container, '2027-03-13').getAttribute('data-drop')).toBe('bad')
    fireEvent.dragOver(cell(container, FREE), { dataTransfer: dt() })
    expect(cell(container, FREE).getAttribute('data-drop')).toBe('ok') // מהזיכרון, בלי לשאול שוב
    await new Promise((r) => setTimeout(r, 250))
    expect(previews(f)).toEqual([FREE, CLASH, RULE]) // חג ושבת לא נשלחים לשרת
  })

  it('שחרור על יום פנוי פותח חלונית אישור, והאישור שולח לשינוי התאריך הקיים', async () => {
    const { f, container } = renderBoard()
    await screen.findByText('מבחן שלי')
    fireEvent.dragStart(chip('מבחן שלי'), { dataTransfer: dt() })
    fireEvent.dragOver(cell(container, FREE), { dataTransfer: dt() })
    await waitFor(() => expect(cell(container, FREE).getAttribute('data-drop')).toBe('ok'))
    fireEvent.drop(cell(container, FREE), { dataTransfer: dt() })
    const dialog = await screen.findByTestId('move-dialog')
    expect(screen.getByRole('dialog').textContent).toMatch(/להעביר את מבחן שלי מ-.+ ל-.+\?/)
    expect(dialog.textContent).toContain('אין התנגשות ביום החדש')
    const go = screen.getByRole('button', { name: 'העברה' })
    expect((go as HTMLButtonElement).disabled).toBe(true) // סיבה היא חובה, כמו במסך האירוע
    fireEvent.change(screen.getByLabelText('סיבה (חובה)'), { target: { value: 'חפיפה עם טיול' } })
    const boardLoads = calls(f, '/calendar/central').length
    fireEvent.click(go)
    await waitFor(() => expect(screen.queryByTestId('move-dialog')).toBeNull())
    const [[url, init]] = f.mock.calls.filter(([u, i]) => String(u).endsWith('/events/7/change-date') && i?.method === 'POST')
    expect(String(url)).toContain('/events/7/change-date')
    expect(JSON.parse(String(init.body))).toMatchObject({ date: FREE, reason: 'חפיפה עם טיול', send_request: false })
    await waitFor(() => expect(calls(f, '/calendar/central').length).toBeGreaterThan(boardLoads)) // הלוח נטען מחדש
  })

  it('שחרור על יום עם התנגשות: סיכום ההתנגשויות ובקשת אישור באותו מסלול', async () => {
    const { f, container } = renderBoard()
    await screen.findByText('מבחן שלי')
    fireEvent.dragStart(chip('מבחן שלי'), { dataTransfer: dt() })
    fireEvent.dragOver(cell(container, CLASH), { dataTransfer: dt() })
    await waitFor(() => expect(cell(container, CLASH).getAttribute('data-drop')).toBe('warn'))
    fireEvent.drop(cell(container, CLASH), { dataTransfer: dt() })
    expect((await screen.findByTestId('move-summary')).textContent).toContain('יש התנגשות אחת, וצריך אישור של חנה')
    expect(screen.getAllByTestId('finding')).toHaveLength(1)
    fireEvent.change(screen.getByLabelText('סיבה (חובה)'), { target: { value: 'סיבה' } })
    fireEvent.click(screen.getByRole('button', { name: 'שליחת בקשה לחנה' }))
    await waitFor(() => expect(screen.queryByTestId('move-dialog')).toBeNull())
    const sent = f.mock.calls.find(([u, i]) => String(u).endsWith('/change-date') && i?.method === 'POST')!
    expect(JSON.parse(String(sent[1].body))).toMatchObject({ date: CLASH, send_request: true })
  })

  it('שחרור על יום אסור לא פותח חלונית', async () => {
    const { container } = renderBoard()
    await screen.findByText('מבחן שלי')
    fireEvent.dragStart(chip('מבחן שלי'), { dataTransfer: dt() })
    fireEvent.dragOver(cell(container, '2027-03-13'), { dataTransfer: dt() })
    fireEvent.drop(cell(container, '2027-03-13'), { dataTransfer: dt() })
    expect(screen.queryByTestId('move-dialog')).toBeNull()
    expect(screen.getByTestId('drag-announce').textContent).toBe('אי אפשר להעביר ליום הזה')
  })

  it('אירוע שאסור לה לשנות לא נגרר, ומסומן "לא ניתן להזיז"', async () => {
    const { f, container } = renderBoard()
    await screen.findByText('מבחן של חנה')
    const other = chip('מבחן של חנה')
    expect(other.getAttribute('data-can-move')).toBe('false')
    expect(fireEvent.dragStart(other, { dataTransfer: dt() })).toBe(false) // הגרירה בוטלה
    expect(other.getAttribute('data-move-blocked')).toBe('true')
    expect(other.getAttribute('data-move-label')).toBe('לא ניתן להזיז')
    expect(screen.getByTestId('drag-announce').textContent).toBe('לא ניתן להזיז את מבחן של חנה')
    fireEvent.dragOver(cell(container, FREE), { dataTransfer: dt() })
    expect(cell(container, FREE).getAttribute('data-drop')).toBeNull()
    fireEvent.keyDown(other, { key: 'ArrowLeft', altKey: true })
    expect(cell(container, FREE).getAttribute('data-drop')).toBeNull()
    expect(previews(f)).toEqual([])
  })

  it('במקלדת: Alt+חץ מזיז יום, Enter פותח את אותה חלונית, Escape מבטל', async () => {
    const { container } = renderBoard()
    await screen.findByText('מבחן שלי')
    const mine = chip('מבחן שלי')
    mine.focus()
    fireEvent.keyDown(mine, { key: 'ArrowLeft', altKey: true }) // ימין-לשמאל: שמאלה = היום הבא
    await waitFor(() => expect(cell(container, FREE).getAttribute('data-drop')).toBe('ok'))
    expect(screen.getByTestId('drag-announce').textContent).toContain('פנוי')
    fireEvent.keyDown(mine, { key: 'Escape' })
    expect(cell(container, FREE).getAttribute('data-drop')).toBeNull()
    fireEvent.keyDown(mine, { key: 'ArrowLeft', altKey: true })
    fireEvent.keyDown(mine, { key: 'ArrowLeft', altKey: true })
    fireEvent.keyDown(mine, { key: 'ArrowLeft', altKey: true })
    await waitFor(() => expect(cell(container, CLASH).getAttribute('data-drop')).toBe('warn'))
    fireEvent.keyDown(mine, { key: 'Enter' })
    expect((await screen.findByTestId('move-summary')).textContent).toContain('צריך אישור של חנה')
  })
})
