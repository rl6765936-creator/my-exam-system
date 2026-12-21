// @vitest-environment jsdom
// משימה 014: מסך לוח המוסד – הזנה ועריכה של חגים וחופשות בטווח תאריכים.
import { QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createQueryClient } from '../queryClient'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import InstitutionCalendar, { toPeriods } from './InstitutionCalendar'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const day = (id: number, date: string, name = 'חופשת חנוכה', type = 'vacation') => ({ id, date, name, type })
const HANUKKAH = ['2031-12-14', '2031-12-15', '2031-12-16'].map((d, i) => day(i + 1, d))
const PURIM = day(9, '2032-03-01', 'פורים', 'holiday')

describe('toPeriods', () => {
  it('ימים רצופים עם אותו שם וסוג הם תקופה אחת', () => {
    expect(toPeriods([...HANUKKAH, PURIM])).toEqual([
      { start: '2031-12-14', end: '2031-12-16', name: 'חופשת חנוכה', type: 'vacation', days: 3 },
      { start: '2032-03-01', end: '2032-03-01', name: 'פורים', type: 'holiday', days: 1 },
    ])
  })

  it('פער של יום, שם אחר או סוג אחר פותחים תקופה חדשה', () => {
    const p = toPeriods([day(1, '2031-12-14'), day(2, '2031-12-16'), day(3, '2031-12-17', 'אחר'), day(4, '2031-12-18', 'אחר', 'holiday')])
    expect(p.map((x) => [x.start, x.end])).toEqual([
      ['2031-12-14', '2031-12-14'], ['2031-12-16', '2031-12-16'], ['2031-12-17', '2031-12-17'], ['2031-12-18', '2031-12-18'],
    ])
  })

  it('תקופה שעוברת חודש ושנה נשארת רצופה', () => {
    expect(toPeriods([day(1, '2031-12-31'), day(2, '2032-01-01')])).toHaveLength(1)
  })
})

function mockServer(days: unknown[]) {
  const calls: { method: string; url: string; body?: unknown }[] = []
  const fetchMock = vi.fn(async (url: string, init: RequestInit = {}) => {
    const method = init.method || 'GET'
    calls.push({ method, url, body: init.body ? JSON.parse(String(init.body)) : undefined })
    const data = method === 'GET' ? days : { ok: true, days: 1 }
    return { ok: true, status: 200, headers: new Headers({ 'content-type': 'application/json' }), json: async () => data }
  })
  vi.stubGlobal('fetch', fetchMock)
  return calls
}

function renderPage() {
  return render(
    <QueryClientProvider client={createQueryClient()}>
      <ToastProvider><InstitutionCalendar /></ToastProvider>
    </QueryClientProvider>,
  )
}

describe('InstitutionCalendar', () => {
  it('מציג תקופה כשורה אחת עם טווח התאריכים', async () => {
    mockServer([...HANUKKAH, PURIM])
    renderPage()
    const row = (await screen.findByText('חופשת חנוכה')).closest('tr')!
    // תאריך עברי, ולידו הלועזי בקטן (FIX80)
    expect(row.textContent).toContain('כ״ט כסלו תשצ״ב 14.12.31 – א׳ טבת תשצ״ב 16.12.31')
    expect(within(row).getByText('3')).toBeTruthy()
    expect(screen.getByText('פורים')).toBeTruthy()
  })

  it('הוספת חופשה בטווח שולחת את הטווח, השם והסוג', async () => {
    const calls = mockServer([])
    renderPage()
    await screen.findByText(T.calendar.empty)
    fireEvent.change(screen.getByLabelText(T.calendar.name), { target: { value: 'חופשת פסח' } })
    fireEvent.change(screen.getByLabelText(T.calendar.start), { target: { value: '2032-04-01' } })
    fireEvent.change(screen.getByLabelText(T.calendar.end), { target: { value: '2032-04-10' } })
    fireEvent.click(screen.getByRole('button', { name: T.calendar.add }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')).toMatchObject({
      url: expect.stringMatching(/\/api\/calendar$/),
      body: { start: '2032-04-01', end: '2032-04-10', type: 'vacation', name: 'חופשת פסח' },
    })
  })

  it('עריכת תקופה טוענת אותה לטופס ושולחת את הטווח הישן והחדש', async () => {
    const calls = mockServer([...HANUKKAH])
    renderPage()
    const row = (await screen.findByText('חופשת חנוכה')).closest('tr')!
    fireEvent.click(within(row).getByRole('button', { name: T.calendar.edit }))
    expect((screen.getByLabelText(T.calendar.start) as HTMLInputElement).value).toBe('2031-12-14')
    // מתחת לשדה התאריך: התאריך העברי של הבחירה (FIX80)
    expect(screen.getByLabelText(T.calendar.start).parentElement!.getAttribute('data-heb')).toBe('כ״ט כסלו תשצ״ב')
    fireEvent.change(screen.getByLabelText(T.calendar.end), { target: { value: '2031-12-21' } })
    fireEvent.click(screen.getByRole('button', { name: T.calendar.save }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true))
    expect(calls.find((c) => c.method === 'PUT')).toMatchObject({
      url: expect.stringMatching(/\/api\/calendar\/period$/),
      body: { old_start: '2031-12-14', old_end: '2031-12-16', start: '2031-12-14', end: '2031-12-21', type: 'vacation', name: 'חופשת חנוכה' },
    })
  })

  it('הסרת תקופה מוחקת את כל הטווח', async () => {
    const calls = mockServer([...HANUKKAH])
    vi.stubGlobal('confirm', () => true)
    renderPage()
    const row = (await screen.findByText('חופשת חנוכה')).closest('tr')!
    fireEvent.click(within(row).getByRole('button', { name: T.calendar.remove }))
    await waitFor(() => expect(calls.some((c) => c.method === 'DELETE')).toBe(true))
    expect(calls.find((c) => c.method === 'DELETE')!.url).toMatch(/\/api\/calendar\/period\?start=2031-12-14&end=2031-12-16$/)
  })
})
