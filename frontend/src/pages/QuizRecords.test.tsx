// @vitest-environment jsdom
// בחנים ונוכחות בצפייה (משימה 052): צפייה ברשומות שנקלטו, וייבוא למרכזות ולמזכירות.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AuthCtx, hasRole, type Me } from '../auth'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { QuizRecords, type QuizRecordRow } from './QuizRecords'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })

const ROWS: QuizRecordRow[] = [
  { id: 1, kind: 'quiz', kind_label: 'בוחן', item: 'בוחן 3', date: '2026-12-08', subject_id: 3, subject: 'תכנות',
    student_id: 5, student: 'דבורה כהן', national_id: '300000015', present: true, result: null, import_id: 9, filename: 'בחנים-דצמבר.xlsx' },
  { id: 2, kind: 'quiz', kind_label: 'בוחן', item: 'בוחן 3', date: '2026-12-08', subject_id: 3, subject: 'תכנות',
    student_id: 6, student: 'רחל לוי', national_id: '300000023', present: false, result: null, import_id: 9, filename: 'בחנים-דצמבר.xlsx' },
]

const VIEWING_IMPORT = {
  import_id: 7, kind: 'viewing', title: 'נוכחות בצפייה', filename: 'צפייה.xlsx', status: 'preview', processing: false, error: null,
  counts: null, can_commit: true, ok: [], unknown: [], duplicates: [], errors: [], warnings: [], already_imported: false,
}

function renderPage(roles: string[], path = '/quiz-records') {
  const fetchMock = vi.fn(async (url: string) => {
    const path = String(url).replace(/^.*\/api/, '')
    if (path === '/imports/7') return json(VIEWING_IMPORT)
    if (path === '/imports/8') return json({ ...VIEWING_IMPORT, import_id: 8, status: 'committed', can_commit: false })
    if (path.startsWith('/basedata')) return json({ subjects: [{ id: 3, name: 'תכנות' }], home_classes: [], specializations: [] })
    return json({ total: 2, items: ROWS })
  })
  vi.stubGlobal('fetch', fetchMock)
  const me = { id: 1, roles } as unknown as Me
  const ctx = { me, has: (...r: string[]) => hasRole(me, ...r) } as never
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}><ToastProvider><AuthCtx.Provider value={ctx}>
      <MemoryRouter initialEntries={[path]}><QuizRecords /></MemoryRouter>
    </AuthCtx.Provider></ToastProvider></QueryClientProvider>,
  )
  const calls = () => fetchMock.mock.calls.map((c) => String(c[0]).replace(/^.*\/api/, '')).filter((p) => p.startsWith('/quiz-records'))
  return { calls, fetchMock }
}

describe('בחנים ונוכחות בצפייה', () => {
  it('מציג את הרשומות שנקלטו עם ת"ז מוסתרת, נוכחות וקובץ המקור', async () => {
    renderPage(['secretary'])
    expect(await screen.findByText('דבורה כהן')).toBeTruthy()
    expect(screen.getByText('*****0015')).toBeTruthy()
    expect(screen.queryByText('300000015')).toBeNull()
    expect(screen.getByText(T.quizzes.present, { selector: 'td span' }).className).toContain('ok')
    expect(screen.getByText(T.quizzes.absent, { selector: 'td span' }).className).toContain('bad')
    expect(screen.getAllByText('בחנים-דצמבר.xlsx')).toHaveLength(2)
    expect(screen.getByText(T.quizzes.total(2, 2))).toBeTruthy()
  })

  it('טאב "צפייה" וסינון "חסרה" נשלחים לשרת', async () => {
    const { calls } = renderPage(['coordinator'])
    await screen.findByText('דבורה כהן')
    expect(calls()[0]).toContain('kind=quiz')
    fireEvent.click(screen.getByRole('button', { name: T.quizzes.kinds.viewing }))
    await waitFor(() => expect(calls().at(-1)).toContain('kind=viewing'))
    fireEvent.change(screen.getByLabelText(T.quizzes.filters.presence), { target: { value: 'false' } })
    await waitFor(() => expect(calls().at(-1)).toContain('present=false'))
  })

  it('קישור מהתראת ייבוא (?import_id=) פותח את התצוגה המקדימה בטאב של סוג הייבוא (FIX60)', async () => {
    const { calls, fetchMock } = renderPage(['coordinator'], '/quiz-records?import_id=7')
    expect(await screen.findByText(T.imports.title('נוכחות בצפייה'))).toBeTruthy()
    expect(fetchMock.mock.calls.some((c) => String(c[0]).endsWith('/api/imports/7'))).toBe(true)
    await waitFor(() => expect(calls().at(-1)).toContain('kind=viewing'))
  })

  it('קישור לייבוא שכבר נשמר: מוצג שהוא נשמר, בלי כפתור שמירה ובלי "לבדיקה בלבד" (FIX60)', async () => {
    renderPage(['coordinator'], '/quiz-records?import_id=8')
    expect(await screen.findByText(T.imports.closed.committed)).toBeTruthy()
    expect(screen.queryByText(T.imports.previewOnly)).toBeNull()
    expect(screen.queryByText(T.imports.save)).toBeNull()
  })

  it('מרכזת ומזכירה רואות את אזור הייבוא; תפקיד-על רק צופה', async () => {
    renderPage(['coordinator'])
    expect(await screen.findByText(T.imports.pick)).toBeTruthy()
    expect(screen.getByRole('button', { name: T.quizzes.template })).toBeTruthy()
    cleanup()
    renderPage(['super_role'])
    await screen.findByText('דבורה כהן')
    expect(screen.queryByText(T.imports.pick)).toBeNull()
  })
})
