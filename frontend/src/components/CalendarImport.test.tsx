// @vitest-environment jsdom
// U15 (#456): ייבוא לוח המוסד מאקסל – תבנית, תצוגה מקדימה, אזהרת המבחנים ושמירה.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import CalendarImport, { blockedExams } from './CalendarImport'
import type { ImportView } from './ImportPreview'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

const EXAM = { id: 7, title: 'מבחן בהיסטוריה', date: '2032-03-22', date_text: 'יום שני, ט׳ ניסן (22.03.32)', owner: 'מרים' }
const OTHER = { id: 3, title: 'מבחן בתנ"ך', date: '2032-03-21', date_text: 'יום ראשון', owner: '' }

const view = (exams: unknown[][] = [[EXAM]]): ImportView => ({
  import_id: 11, kind: 'calendar', title: 'לוח המוסד: חגים וחופשות', status: 'preview', processing: false, error: null,
  can_commit: true,
  ok: exams.map((ex, i) => ({ line: i + 2, row: { 'שם': `תקופה ${i}` }, data: { name: `חופשה: תקופה ${i}`, exams: ex } as never })),
  unknown: [], duplicates: [], errors: [], already_imported: false, already_imported_at: null,
})

function mockServer(preview: ImportView) {
  const calls: { method: string; url: string }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const method = init.method || 'GET'
    calls.push({ method, url: String(url).replace(/^.*\/api/, '') })
    if (String(url).endsWith('/imports/preview')) return json(preview)
    if (String(url).endsWith('/commit')) return json({ import_id: 11, saved: 1, queued: 0, duplicates: 0, errors: 0, report: null })
    return json({ ok: true })
  }))
  return calls
}

function upload() {
  const input = document.querySelector('input[type=file]') as HTMLInputElement
  const f = new File(['x'], 'calendar.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })
  fireEvent.change(input, { target: { files: [f] } })
}

describe('blockedExams', () => {
  it('מאחד מבחן שמופיע בשתי שורות וממיין לפי תאריך', () => {
    expect(blockedExams(view([[EXAM], [EXAM, OTHER]])).map((e) => e.id)).toEqual([3, 7])
  })

  it('בלי מבחנים – רשימה ריקה', () => {
    expect(blockedExams(view([[]]))).toEqual([])
  })
})

describe('CalendarImport', () => {
  it('העלאה מציגה תצוגה מקדימה ואת המבחנים שנקבעו בימים שייחסמו', async () => {
    const calls = mockServer(view())
    render(<ToastProvider><CalendarImport onSaved={vi.fn()} /></ToastProvider>)
    upload()
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain(T.calendarImport.examsTitle(1))
    expect(alert.textContent).toContain(T.calendarImport.exam(EXAM.title, EXAM.date_text, EXAM.owner))
    expect(alert.textContent).toContain(T.calendarImport.examsNote)
    expect(screen.getByText(T.calendarImport.okLabel)).toBeTruthy()
    expect(calls).toEqual([{ method: 'POST', url: '/imports/preview' }])
  })

  it('בלי מבחנים בימים האלה – אין אזהרה', async () => {
    mockServer(view([[]]))
    render(<ToastProvider><CalendarImport onSaved={vi.fn()} /></ToastProvider>)
    upload()
    await screen.findByText(T.imports.title('לוח המוסד: חגים וחופשות'))
    expect(screen.queryByText(T.calendarImport.examsNote)).toBeNull()
  })

  it('שמירה שולחת commit, מרעננת את הלוח ומדווחת כמה נוסף', async () => {
    const calls = mockServer(view())
    const onSaved = vi.fn()
    render(<ToastProvider><CalendarImport onSaved={onSaved} /></ToastProvider>)
    upload()
    fireEvent.click(await screen.findByRole('button', { name: T.imports.save }))
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(calls.at(-1)).toEqual({ method: 'POST', url: '/imports/11/commit' })
    expect(screen.getByText(T.calendarImport.done(1))).toBeTruthy()
    expect(screen.queryByText(T.calendarImport.examsNote)).toBeNull()
  })

  it('הורדת התבנית מבקשת את תבנית הלוח', async () => {
    const calls = mockServer(view())
    vi.stubGlobal('URL', { ...URL, createObjectURL: () => 'blob:x', revokeObjectURL: () => {} })
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    render(<ToastProvider><CalendarImport onSaved={vi.fn()} /></ToastProvider>)
    fireEvent.click(screen.getByRole('button', { name: T.calendarImport.downloadTemplate }))
    await waitFor(() => expect(calls.some((c) => c.url === '/imports/templates/calendar.xlsx')).toBe(true))
  })
})
