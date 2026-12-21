// @vitest-environment jsdom
// לשונית "נוכחות ותוצאות" בדף המבחן (Issue #144, שני שלבים – U1 #184): סינון "טרם הוזן", עדכון ידני,
// ורשימת מי שלא עברה לפי ת"ז.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { EventAttendance, type ResultsView } from './EventAttendance'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

const row = (id: number, name: string, status: string, label: string, nid = '123456782') => ({
  id, student_id: 100 + id, name, national_id: nid, status, status_label: label, source: 'import', score: null,
})

// שלב 1: הוזנה נוכחות לחלק מהמשתתפות
const VIEW: ResultsView = {
  event_id: 7, list_status: 'pending', stage: 'failed', can_enter_failed: false,
  allowed_statuses: ['present', 'absent'], approved_by: null, approved_at: null, store_score: false,
  counts: { not_entered: 1, present: 2, absent: 1, passed: 0, failed: 0, postponed: 0 },
  rows: [row(1, 'אסתי', 'present', 'נכחה'), row(2, 'בתיה', 'absent', 'נעדרה'), row(3, 'גילה', 'present', 'נכחה'),
    row(4, 'דינה', 'not_entered', 'טרם הוזן')],
}

// שלב 2: כל הנוכחות הוזנה – אפשר להזין את רשימת מי שלא עברה
const READY: ResultsView = {
  ...VIEW, can_enter_failed: true,
  counts: { not_entered: 0, present: 2, absent: 1, passed: 0, failed: 0, postponed: 0 },
  rows: [row(1, 'אסתי', 'present', 'נכחה', '111111118'), row(2, 'בתיה', 'absent', 'נעדרה', '222222226'),
    row(3, 'גילה', 'present', 'נכחה', '033333334')],
}

const calls = (m: ReturnType<typeof vi.fn>) =>
  m.mock.calls.map((c) => [String(c[0]).replace(/^.*\/api/, ''), c[1]?.method ?? 'GET', c[1]?.body ?? null])

function renderTab(view: ResultsView, after: unknown = { ok: true }) {
  const fetchMock = vi.fn((url: string, init?: RequestInit) =>
    Promise.resolve(json(String(url).endsWith('/results') && (init?.method ?? 'GET') === 'GET' ? view : after)))
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><EventAttendance eventId={7} /></ToastProvider></QueryClientProvider>)
  return fetchMock
}

describe('נוכחות ותוצאות במבחן', () => {
  it('מציג כל משתתפת עם הסטטוס, ת"ז מוסתרת', async () => {
    renderTab(VIEW)
    expect(await screen.findByText('אסתי')).toBeTruthy()
    expect(screen.getAllByText('*****6782')).toHaveLength(4)
    expect(screen.queryByText('123456782')).toBeNull()
  })

  it('סינון "טרם הוזן" משאיר רק את מי שעוד לא הוזנה', async () => {
    renderTab(VIEW)
    await screen.findByText('אסתי')
    fireEvent.click(screen.getByRole('checkbox'))
    expect(screen.queryByText('אסתי')).toBeNull()
    expect(screen.getByText('דינה')).toBeTruthy()
  })

  it('תיקון ידני שולח PATCH לשורה', async () => {
    const fetchMock = renderTab(VIEW)
    await screen.findByText('אסתי')
    fireEvent.change(screen.getByLabelText(`${T.attendance.cols.edit}: דינה`), { target: { value: 'absent' } })
    await waitFor(() => expect(calls(fetchMock)).toContainEqual(['/results/4', 'PATCH', JSON.stringify({ status: 'absent' })]))
  })

  it('בשלב הנוכחות אפשר לבחור רק נכחה / נעדרה', async () => {
    renderTab(VIEW)
    await screen.findByText('אסתי')
    const sel = screen.getByLabelText(`${T.attendance.cols.edit}: אסתי`) as HTMLSelectElement
    expect([...sel.options].map((o) => o.value)).toEqual(['present', 'absent'])
    expect(screen.getByTestId('stage').textContent).toBe(T.attendance.stage.failed)
  })

  it('כל עוד יש "טרם הוזן" – אי אפשר להזין את רשימת מי שלא עברה', async () => {
    renderTab(VIEW)
    expect(await screen.findByText(T.attendance.failedNeedsAttendance(1))).toBeTruthy()
    expect(screen.queryByLabelText(T.attendance.failedLabel)).toBeNull()
  })

  it('רשימת מי שלא עברה לפי ת"ז: בודקת, מציגה את השמות ושולחת', async () => {
    const fetchMock = renderTab(READY)
    const box = await screen.findByLabelText(T.attendance.failedLabel)
    fireEvent.change(box, { target: { value: '33333334\n' } }) // בלי האפס המוביל
    fireEvent.click(screen.getByRole('button', { name: T.attendance.failedCheck }))
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText(T.attendance.failedSummary(1, 1))).toBeTruthy()
    expect(within(dialog).getByText('גילה')).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('button', { name: T.attendance.failedConfirm }))
    await waitFor(() => expect(calls(fetchMock)).toContainEqual(
      ['/events/7/results/failed', 'POST', JSON.stringify({ national_ids: ['33333334'] })]))
  })

  it('ת"ז לא מוכרת או של מי שנעדרה – שגיאה, והכפתור נעול', async () => {
    renderTab(READY)
    const box = await screen.findByLabelText(T.attendance.failedLabel)
    fireEvent.change(box, { target: { value: '999999998, 222222226' } })
    expect(screen.getByText(T.attendance.failedUnknown('999999998'))).toBeTruthy()
    expect(screen.getByText(T.attendance.failedNotPresent('בתיה'))).toBeTruthy()
    expect((screen.getByRole('button', { name: T.attendance.failedCheck }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('אחרי שהתוצאות הוזנו: בלי ייבוא, והעדכון רק לתוצאה סופית', async () => {
    renderTab({ ...READY, list_status: 'approved', stage: 'done', can_enter_failed: false,
      allowed_statuses: ['passed', 'failed', 'absent'], approved_by: 'שרה', approved_at: '2027-01-05T10:00:00',
      rows: [row(1, 'אסתי', 'passed', 'עברה')] })
    await screen.findByText('אסתי')
    expect(screen.queryByText(T.attendance.importTitle)).toBeNull()
    const sel = screen.getByLabelText(`${T.attendance.cols.edit}: אסתי`) as HTMLSelectElement
    expect([...sel.options].map((o) => o.value)).toEqual(['passed', 'failed', 'absent'])
  })
})

describe('מזכירה שאינה משויכת למרכזת המבחן (U5, #412)', () => {
  it('רואה את הטבלה, בלי ייבוא, בלי רשימת מי שלא עברה ובלי תיקון ידני', async () => {
    renderTab({ ...READY, can_enter: false })
    expect(await screen.findByText('אסתי')).toBeTruthy()
    expect(screen.getByTestId('not-assigned').textContent).toBe(T.attendance.notAssigned)
    expect(screen.queryByLabelText(T.attendance.failedLabel)).toBeNull()
    expect(screen.queryByLabelText(T.attendance.importTitle)).toBeNull()
    expect(screen.queryByRole('combobox')).toBeNull()
  })
})
