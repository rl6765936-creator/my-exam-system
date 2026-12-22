// @vitest-environment jsdom
// אישור זכאות (M3, #148 חלק 031): אישור מרוכז של המסומנות, דחייה עם נימוק חובה, ניסיונות קודמים.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { EligibilityTable, type EligibilityRow } from './EligibilityTable'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const M = T.makeups

const ROWS: EligibilityRow[] = [
  { id: 11, student: 'דבורה כהן', event: 'לקויות למידה', event_date: '2026-12-01', reason: 'absent', reason_label: 'נעדרה',
    attempt: 1, previous: [], waiting_school_days: 1, overdue: false },
  { id: 12, student: 'רחל לוי', event: 'לקויות למידה', event_date: '2026-12-01', reason: 'failed', reason_label: 'לא עברה',
    attempt: 2, previous: [{ attempt: 1, status: 'failed', result: 'failed', result_label: 'לא עברה' }], waiting_school_days: 6, overdue: true },
  { id: 13, student: 'שרה אברהם', event: 'דידקטיקה', event_date: '2026-11-20', reason: 'absent', reason_label: 'נעדרה',
    attempt: 1, previous: [], by_secretary: true },
]

function setup() {
  const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () => json({ ok: true }))
  vi.stubGlobal('fetch', fetchMock)
  const onDone = vi.fn()
  render(<ToastProvider><EligibilityTable rows={ROWS} onDone={onDone} /></ToastProvider>)
  const posts = () => fetchMock.mock.calls.map((c) => ({ url: String(c[0]), body: JSON.parse(String(c[1]?.body ?? '{}')) }))
  return { posts, onDone, fetchMock }
}

describe('תור אישור הזכאות', () => {
  it('מציג ניסיונות קודמים ותוצאותיהם, ותזכורת לבקשה שממתינה זמן רב', () => {
    setup()
    expect(screen.getByText(`${M.attemptOf(1)}: לא עברה`)).toBeTruthy()
    expect(screen.getAllByText(M.noPrevious)).toHaveLength(2)
    expect(screen.getAllByText(M.reminder)).toHaveLength(1)
    expect(screen.getByText(M.bySecretary)).toBeTruthy()
  })

  it('אישור מרוכז שולח רק את המסומנות, כל אחת לחוד, ומציג סיכום (U9)', async () => {
    const { posts, onDone, fetchMock } = setup()
    // בלי בחירה אין פס פעולות
    expect(screen.queryByRole('region', { name: T.bulk.bar })).toBeNull()
    fireEvent.click(screen.getByLabelText(M.select('דבורה כהן')))
    fireEvent.click(screen.getByLabelText(M.select('רחל לוי')))
    expect(screen.getByText(T.bulk.selected(2))).toBeTruthy()
    fetchMock.mockImplementationOnce(async () => json({ ok: true, done: 1, failed: 1,
      results: [{ id: 11, ok: true, reason: null }, { id: 12, ok: false, reason: 'עבר המועד לאישור' }] }))
    fireEvent.click(screen.getByRole('button', { name: M.approveSelected(2) }))
    await waitFor(() => expect(onDone).toHaveBeenCalled())
    const p = posts()[0]
    expect(p.url).toContain('/makeup-requests/eligibility')
    expect(p.body).toEqual({ ids: [11, 12], approve: true, partial: true })
    // "1 אושרו, 1 לא אושרו", והסיבה לזו שלא בוצעה
    expect(await screen.findByText(T.bulk.approved(1, 1))).toBeTruthy()
    expect(screen.getByText(/עבר המועד לאישור/)).toBeTruthy()
    fireEvent.click(screen.getAllByRole('button', { name: T.bulk.close }).at(-1)!)
    // מה שאושר יצא מהרשימה; מה שנכשל נשאר
    expect(screen.queryByText('דבורה כהן')).toBeNull()
    expect(screen.getByText('רחל לוי')).toBeTruthy()
  })

  it('סימון הכול, ו"בחירת כל ה-X שמתאימות"', () => {
    setup()
    fireEvent.click(screen.getByLabelText(M.select('דבורה כהן')))
    fireEvent.click(screen.getByRole('button', { name: T.bulk.selectAllMatching(3) }))
    expect(screen.getByRole('button', { name: M.approveSelected(3) })).toBeTruthy()
    fireEvent.click(screen.getByLabelText(M.selectAll))
    expect(screen.queryByRole('region', { name: T.bulk.bar })).toBeNull()
    fireEvent.click(screen.getByLabelText(M.selectAll))
    expect(screen.getByRole('button', { name: M.approveSelected(3) })).toBeTruthy()
  })

  it('דחיית הנבחרות – נימוק אחד לכולן', async () => {
    const { posts, fetchMock } = setup()
    fireEvent.click(screen.getByLabelText(M.selectAll))
    fireEvent.click(screen.getByRole('button', { name: T.bulk.reject }))
    fetchMock.mockImplementationOnce(async () => json({ ok: true, done: 3, failed: 0, results: [] }))
    fireEvent.change(screen.getByLabelText(T.bulk.rejectReason), { target: { value: 'חסר אישור' } })
    fireEvent.click(within(screen.getByRole('region', { name: T.bulk.bar })).getByRole('button', { name: T.bulk.rejectSend }))
    await waitFor(() => expect(posts()).toHaveLength(1))
    expect(posts()[0].body).toEqual({ ids: [11, 12, 13], approve: false, note: 'חסר אישור', show_note_to_student: false, partial: true })
    expect(await screen.findByText(T.bulk.rejected(3, 0))).toBeTruthy()
  })

  it('דחייה – אחת, ואי אפשר בלי נימוק', async () => {
    const { posts } = setup()
    fireEvent.click(screen.getAllByRole('button', { name: M.reject })[0])
    const send = screen.getAllByRole('button', { name: M.reject }).find((b) => b.className.includes('danger')) as HTMLButtonElement
    expect(send.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText(M.rejectLabel), { target: { value: 'לא הציגה אישור' } })
    fireEvent.click(send)
    await waitFor(() => expect(posts()).toHaveLength(1))
    expect(posts()[0].body).toEqual({ ids: [11], approve: false, note: 'לא הציגה אישור', show_note_to_student: false })
  })

  it('דחייה עם נימוק שהתלמידה תראה (FIX54)', async () => {
    const { posts } = setup()
    fireEvent.click(screen.getAllByRole('button', { name: M.reject })[0])
    fireEvent.change(screen.getByLabelText(M.rejectLabel), { target: { value: 'חסר אישור רפואי' } })
    fireEvent.click(screen.getByLabelText(M.showNoteToStudent))
    const send = screen.getAllByRole('button', { name: M.reject }).find((b) => b.className.includes('danger')) as HTMLButtonElement
    fireEvent.click(send)
    await waitFor(() => expect(posts()).toHaveLength(1))
    expect(posts()[0].body).toEqual({ ids: [11], approve: false, note: 'חסר אישור רפואי', show_note_to_student: true })
  })
})
