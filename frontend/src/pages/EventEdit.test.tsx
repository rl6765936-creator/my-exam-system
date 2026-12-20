// @vitest-environment jsdom
// E6 (#155): תיקון פרטים אחרי הפרסום (התיבה "לעדכן את התלמידות" מסומנת כברירת מחדל) ולשונית ההיסטוריה.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { changedDetails, detailsForm } from '../eventEdit'
import { EditDetails } from './EditDetails'
import { History } from './EventHistory'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const EVENT = {
  id: 7, title: 'מבחן בלקויות למידה', time: '09:00', duration_minutes: 90, teacher_name: 'לאה',
  description: 'פרקים 1–3', internal_notes: null,
}

function mockFetch(payload: unknown) {
  const fetchMock = vi.fn().mockResolvedValue(
    new Response(JSON.stringify(payload), { status: 200, headers: { 'content-type': 'application/json' } }))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function wrap(node: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}>{node}</QueryClientProvider>)
}

describe('גוף הבקשה של תיקון פרטים', () => {
  it('שולח רק שדות ששונו, משך בדקות (בטופס בשעות), ושדה שרוקן כ-null', () => {
    const o = detailsForm(EVENT)
    expect(o.internal_notes).toBe('')
    expect(o.duration_minutes).toBe('1.5')
    expect(changedDetails(o, { ...o })).toEqual({})
    expect(changedDetails(o, { ...o, time: '11:30', duration_minutes: '2', teacher_name: '' }))
      .toEqual({ time: '11:30', duration_minutes: 120, teacher_name: null })
  })
  it('לא שולח שדות שאינם ברשימה המותרת', () => {
    const o = detailsForm({ ...EVENT, date: '2027-01-01' } as never)
    expect(Object.keys(o).sort()).toEqual(['description', 'duration_minutes', 'internal_notes', 'teacher_name', 'time', 'title'])
  })
})

describe('מסך תיקון פרטים', () => {
  it('התיבה "לעדכן את התלמידות" מסומנת כברירת מחדל ונשלחת', async () => {
    const fetchMock = mockFetch(EVENT)
    const onClose = vi.fn()
    wrap(<EditDetails e={EVENT} onClose={onClose} />)
    const box = screen.getByLabelText('לעדכן את התלמידות') as HTMLInputElement
    expect(box.checked).toBe(true)
    expect(screen.queryByLabelText(/תאריך/)).toBeNull()
    fireEvent.change(screen.getByDisplayValue('לאה'), { target: { value: 'רחל' } })
    fireEvent.click(screen.getByText('שמירה'))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    const [url, init] = fetchMock.mock.calls[0]
    expect(String(url)).toContain('/events/7/details')
    expect(init.method).toBe('PATCH')
    expect(JSON.parse(init.body)).toEqual({ teacher_name: 'רחל', notify_students: true })
  })
  it('אם הורידו את הסימון – לא מעדכנים את התלמידות', async () => {
    const fetchMock = mockFetch(EVENT)
    const onClose = vi.fn()
    wrap(<EditDetails e={EVENT} onClose={onClose} />)
    fireEvent.click(screen.getByLabelText('לעדכן את התלמידות'))
    fireEvent.change(screen.getByDisplayValue('09:00'), { target: { value: '10:00' } })
    fireEvent.click(screen.getByText('שמירה'))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ time: '10:00', notify_students: false })
  })
})

describe('לשונית היסטוריה', () => {
  it('מציגה כל שינוי עם מי, מתי, לפני ואחרי בעברית, סיבה, מאשרת ומי הקלידה', async () => {
    const fetchMock = mockFetch([
      { id: 1, action: 'יצירה', at: '2026-12-01T09:00:00', actor: 'מרים דהן', typed_by: 'שרה כהן', approver: null, reason: null,
        changes: [{ field: 'type', label: 'סוג', old: null, new: 'מבחן פנימי' }] },
      { id: 2, action: 'תיקון פרטים', at: '2026-12-02T10:00:00', actor: 'מרים דהן', typed_by: null, approver: null, reason: null,
        changes: [{ field: 'time', label: 'שעה', old: '09:00', new: '11:30' }, { field: 'teacher_name', label: 'מורה', old: 'לאה', new: 'רחל' }] },
      { id: 3, action: 'שינוי תאריך', at: '2026-12-03T10:00:00', actor: 'מרים דהן', typed_by: null, approver: 'חנה וולף', reason: 'טיול שנתי',
        changes: [{ field: 'date', label: 'תאריך', old: 'יום שני, 4.1.2027', new: 'יום שלישי, 5.1.2027' }] },
    ])
    wrap(<History id={7} />)
    expect(await screen.findByText('תיקון פרטים')).toBeTruthy()
    expect(String(fetchMock.mock.calls[0][0])).toContain('/audit?entity=event&entity_id=7')
    expect(screen.getByText('שעה')).toBeTruthy()
    expect(screen.getByText('11:30')).toBeTruthy()
    expect(screen.getByText('הוקלד על ידי שרה כהן')).toBeTruthy()
    expect(screen.getByText('אישרה: חנה וולף')).toBeTruthy()
    expect(screen.getByText('טיול שנתי')).toBeTruthy()
    expect(screen.getByText('מבחן פנימי')).toBeTruthy()
    expect(screen.getAllByTestId('history-row')).toHaveLength(4)
    expect(screen.queryByText('teacher_name')).toBeNull()
  })
  it('אין שינויים – הודעה ריקה', async () => {
    mockFetch([])
    wrap(<History id={7} />)
    expect(await screen.findByText('עדיין אין שינויים באירוע')).toBeTruthy()
  })
})
