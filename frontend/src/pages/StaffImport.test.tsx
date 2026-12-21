// @vitest-environment jsdom
// ייבוא צוות מאקסל (U14, #455): תצוגה מקדימה (חדשות, עדכונים, בלי שינוי, שגיאות), שמירה, וסיסמאות להדפסה.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { StaffPreview, StaffResult, type StaffReport, type StaffView } from './StaffImport'

const X = T.staffImport

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })

const data = (action: 'create' | 'update' | 'same', username: string, extra: object = {}) => ({
  action, username, full_name: `שם ${username}`, roles: ['coordinator'], changes: [], coordinators: [], ...extra,
})

const VIEW: StaffView = {
  import_id: 7, status: 'preview', can_commit: true,
  ok: [
    { id: 1, line: 2, row: {}, data: data('create', 'rachel') },
    { id: 2, line: 3, row: {}, data: data('update', 'miriam', { changes: ['טלפון', 'תפקיד'] }) },
    { id: 3, line: 4, row: {}, data: data('same', 'chana') },
    { id: 4, line: 5, row: {}, data: data('create', 'shoshana', { roles: ['secretary'], coordinators: ['rachel'] }) },
  ],
  errors: [{ id: 5, line: 6, row: { 'שם מלא': 'בלי תפקיד', 'שם משתמש': 'x1', 'תפקיד': 'מנהלת' }, reason: 'תפקיד לא מוכר: "מנהלת"' }],
  duplicates: [{ id: 6, line: 7, row: { 'שם מלא': 'רחל שוב', 'שם משתמש': 'rachel', 'תפקיד': 'מרכזת' }, reason: 'שורה כפולה' }],
}

const REPORT: StaffReport = {
  created: 2, updated: 1, unchanged: 1, skipped_assignments: [],
  passwords: [{ full_name: 'שם rachel', username: 'rachel', password: 'abc234xyz9' },
    { full_name: 'שם shoshana', username: 'shoshana', password: 'pqr567stu8' }],
}

function mount(view: StaffView, onDone = vi.fn()) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const path = String(url).replace(/^.*\/api/, '')
    if (init?.method === 'POST' && path.endsWith('/commit')) return json({ import_id: 7, saved: 3, report: REPORT })
    if (init?.method === 'POST' && path.endsWith('/cancel')) return json({ ok: true })
    return json(view)
  })
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><MemoryRouter>
    <StaffPreview p={view} onDone={onDone} />
  </MemoryRouter></ToastProvider></QueryClientProvider>)
  const posts = () => fetchMock.mock.calls.filter((c) => c[1]?.method === 'POST').map((c) => String(c[0]).replace(/^.*\/api/, ''))
  return { posts, onDone }
}

const group = (tone: string) => document.querySelector(`[data-group="${tone}"]`) as HTMLElement

describe('ייבוא צוות: תצוגה מקדימה', () => {
  it('מפרידה בין חדשות, עדכונים, בלי שינוי ושגיאות', () => {
    mount(VIEW)
    expect(group('ok').querySelector('summary')!.textContent).toBe(`${X.groupNew}: 2`)
    expect(group('bad').querySelector('summary')!.textContent).toBe(`${X.groupErrors}: 2`)
    expect(within(group('ok')).getByText('rachel')).toBeTruthy()
    expect(within(group('ok')).getByText(X.coordinatorsOf(['rachel']))).toBeTruthy()
    expect(within(group('mark')).getByText(X.changes(['טלפון', 'תפקיד']))).toBeTruthy()
    expect(within(group('')).getByText('chana')).toBeTruthy()
    // שגיאה וכפולה בקובץ – שתיהן בקבוצת השגיאות, עם הסיבה
    const errors = within(group('bad'))
    expect(errors.getByText('תפקיד לא מוכר: "מנהלת"')).toBeTruthy()
    expect(errors.getByText(X.duplicate)).toBeTruthy()
    expect(screen.getByRole('button', { name: X.save(3) })).toBeTruthy()
  })

  it('שמירה שולחת commit ומחזירה את הדוח', async () => {
    const { posts, onDone } = mount(VIEW)
    fireEvent.click(screen.getByRole('button', { name: X.save(3) }))
    await waitFor(() => expect(onDone).toHaveBeenCalledWith(REPORT))
    expect(posts()).toEqual(['/admin/staff-import/7/commit'])
  })

  it('בלי חדשות ועדכונים – אין מה לשמור', () => {
    mount({ ...VIEW, ok: [VIEW.ok[2]] })
    expect((screen.getByRole('button', { name: X.save(0) }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText(X.nothingToSave)).toBeTruthy()
  })

  it('ביטול שולח cancel', async () => {
    const { posts, onDone } = mount(VIEW)
    fireEvent.click(screen.getByRole('button', { name: X.cancel }))
    await waitFor(() => expect(onDone).toHaveBeenCalled())
    expect(posts()).toEqual(['/admin/staff-import/7/cancel'])
  })
})

describe('ייבוא צוות: אחרי השמירה', () => {
  it('פתק לכל משתמשת חדשה עם שם המשתמש והסיסמה הזמנית, וכפתור הדפסה', () => {
    window.print = vi.fn()
    render(<StaffResult report={REPORT} />)
    const notes = screen.getByTestId('passwords').querySelectorAll('.pw-note')
    expect(notes).toHaveLength(2)
    expect(notes[0].textContent).toContain('rachel')
    expect(notes[0].textContent).toContain('abc234xyz9')
    expect(screen.getByText(X.passwordsNote)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: new RegExp(X.print) }))
    expect(window.print).toHaveBeenCalledTimes(1)
  })

  it('בלי משתמשות חדשות – אין רשימת סיסמאות', () => {
    render(<StaffResult report={{ ...REPORT, created: 0, passwords: [], skipped_assignments: ['שושנה ← rachel'] }} />)
    expect(screen.queryByTestId('passwords')).toBeNull()
    expect(screen.getByText(/שושנה ← rachel/)).toBeTruthy()
  })
})
