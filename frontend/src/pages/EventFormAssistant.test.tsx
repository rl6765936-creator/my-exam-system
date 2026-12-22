// @vitest-environment jsdom
// עוזרת חכמה (החלטה 1740): טופס אירוע חדש מתמלא מה-state של הניווט, והבדיקות הרגילות רצות כרגיל
// (בדיקה בלי שמירה ב-/conflicts/check). העוזרת לא שומרת: אין קריאה ל-POST /events עד לחיצה.
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import EventForm from './EventForm'
import type { AssistantState } from '../assistant'

const auth = vi.hoisted(() => ({ current: {} as { me: any; has: (...r: string[]) => boolean } }))
vi.mock('../auth', () => ({ useAuth: () => auth.current }))

const COORD = {
  me: { id: 5, full_name: 'מרים', groups: [{ group_type: 'specialization', group_id: 3, name: 'חינוך מיוחד' }] },
  has: (...r: string[]) => r.includes('coordinator'),
}
const SECRETARY = { me: { id: 9, full_name: 'שרה', groups: [] }, has: (...r: string[]) => r.includes('secretary') }
const BASE = {
  coordinators: [{ id: 5, name: 'מרים', specialization_ids: [3], kodesh: false }],
  specializations: [{ id: 3, name: 'חינוך מיוחד' }], home_classes: [],
  subjects: [{ id: 1, name: 'לקויות למידה', coordinator_id: 5 }],
}

function renderWith(state: AssistantState | null, url = '/events/new') {
  const calls: { url: string; method: string; body: any }[] = []
  vi.stubGlobal('fetch', vi.fn(async (u: string, init?: RequestInit) => {
    calls.push({ url: String(u), method: init?.method || 'GET', body: init?.body ? JSON.parse(String(init.body)) : null })
    const s = String(u)
    const body = s.includes('/basedata') ? BASE : s.includes('/conflicts/check') ? { clashes: [], ok: true }
      : s.includes('/load-map') ? { days: [] } : []
    return new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
  }))
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[{ pathname: url, state }]}><EventForm /></MemoryRouter>
    </QueryClientProvider>,
  )
  return calls
}

const SUMMARY = { message: 'פתחתי', filled: [], missing: [] }

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('טופס אירוע מהעוזרת', () => {
  it('מרכזת: השדות מתמלאים, והבדיקה הרגילה רצה – בלי שמירה', async () => {
    auth.current = COORD
    const calls = renderWith({
      assistantSummary: SUMMARY,
      assistantEvent: { type: 'internal_exam', subject_id: 1, title: 'לקויות למידה', group: 'specialization:3', date: '2030-01-15', time: '10:00', duration_hours: 1.5, description: 'פרקים 1–3' },
    })
    await screen.findByText('אירוע חדש')
    await waitFor(() => expect(screen.getAllByDisplayValue('לקויות למידה').length).toBe(2)) // המקצוע והשם
    expect(screen.getByDisplayValue('10:00')).toBeTruthy()
    expect(screen.getByDisplayValue('1.5')).toBeTruthy()
    expect(screen.getByDisplayValue('פרקים 1–3')).toBeTruthy()
    expect(screen.getByDisplayValue('חינוך מיוחד')).toBeTruthy()
    await waitFor(() => expect(calls.some((c) => c.url.includes('/conflicts/check'))).toBe(true), { timeout: 2000 })
    const check = calls.find((c) => c.url.includes('/conflicts/check'))!
    expect(check.body).toMatchObject({ type: 'internal_exam', subject_id: 1, group_type: 'specialization', group_id: 3, date: '2030-01-15', time: '10:00', duration_minutes: 90 })
    expect(calls.some((c) => c.method === 'POST' && /\/events$/.test(c.url))).toBe(false)
  })

  it('מזכירה: נבחרת המרכזת של המקצוע ("בשם מרכזת")', async () => {
    auth.current = SECRETARY
    renderWith({ assistantSummary: SUMMARY, assistantEvent: { subject_id: 1, title: 'לקויות למידה', on_behalf_of: 5 } })
    await screen.findByText('אירוע חדש')
    await waitFor(() => expect(screen.getByDisplayValue('מרים')).toBeTruthy())
  })

  it('מהשיחה ("פתחי את הטופס"): גלילה לכפתור "בדיקה ופרסום"', async () => {
    auth.current = COORD
    const scrolled: string[] = []
    Element.prototype.scrollIntoView = function (this: Element) { scrolled.push(this.id) } as any
    renderWith({ assistantSummary: SUMMARY, assistantScroll: true, assistantEvent: { type: 'internal_exam', subject_id: 1, title: 'לקויות למידה' } })
    await screen.findByText('אירוע חדש')
    await waitFor(() => expect(scrolled).toContain('ef-publish'))
    delete (Element.prototype as any).scrollIntoView
  })

  it('בלי state: טופס ריק כרגיל', async () => {
    auth.current = COORD
    renderWith(null)
    await screen.findByText('אירוע חדש')
    expect(screen.queryByDisplayValue('לקויות למידה')).toBeNull()
  })
})
