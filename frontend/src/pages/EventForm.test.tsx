// @vitest-environment jsdom
// טופס אירוע (משימה 059): כל סוג מציג רק את השדות שלו, מבחן חיצוני נעול, ושדות חובה מסומנים ונבדקים.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import EventForm from './EventForm'

const auth = vi.hoisted(() => ({
  current: {} as { me: any; has: (...r: string[]) => boolean },
}))
vi.mock('../auth', () => ({ useAuth: () => auth.current }))

const COORD = {
  me: { id: 5, full_name: 'מרים', groups: [{ group_type: 'specialization', group_id: 3, name: 'חינוך מיוחד' }] },
  has: (...r: string[]) => r.includes('coordinator'),
}
const KODESH = {
  me: { id: 6, full_name: 'ברכה', groups: [{ group_type: 'home_class', group_id: 1, name: "שנה א' – כיתה 1" }, { group_type: 'institution', group_id: null, name: 'כל המוסד' }] },
  has: (...r: string[]) => r.includes('coordinator'),
}
const SECRETARY = { me: { id: 9, full_name: 'שרה', groups: [] }, has: (...r: string[]) => r.includes('secretary') }

beforeEach(() => { auth.current = COORD })

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const BASE = { coordinators: [{ id: 5, name: 'מרים', specialization_ids: [3], kodesh: false }, { id: 6, name: 'ברכה', specialization_ids: [], kodesh: true }], specializations: [{ id: 3, name: 'חינוך מיוחד' }], home_classes: [{ id: 1, name: "שנה א' – כיתה 1" }], subjects: [{ id: 1, name: 'לקויות למידה', coordinator_id: 5 }] }

function renderForm() {
  const fetchMock = vi.fn().mockImplementation(async (url: string) =>
    new Response(JSON.stringify(String(url).includes('/basedata') ? BASE : []), { status: 200, headers: { 'content-type': 'application/json' } }))
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><EventForm /></MemoryRouter>
    </QueryClientProvider>,
  )
  return fetchMock
}

const pick = (label: string) => fireEvent.click(screen.getByRole('button', { name: label }))
const has = (text: string) => screen.queryByText(text, { exact: false }) !== null

describe('טופס אירוע לפי סוג', () => {
  it('מבחן פנימי: ימים חסומים ושדות דחייה פתוחים, בלי תקופת הכנה', async () => {
    renderForm()
    await screen.findByText('אירוע חדש')
    expect(has('ימים חסומים לפני')).toBe(true)
    expect(has('ניתן לבקש דחייה')).toBe(true)
    expect(has('תחילת תקופת הכנה')).toBe(false)
    expect((screen.getByLabelText('ניתן לבקש דחייה', { exact: false }) as HTMLInputElement).disabled).toBe(false)
  })

  it('מבחן חיצוני: קבוע ושדות הדחייה נעולים', async () => {
    renderForm()
    await screen.findByText('אירוע חדש')
    pick('מבחן חיצוני')
    expect(screen.getByTestId('fixed-locked')).toBeTruthy()
    expect((screen.getByLabelText('ניתן לבקש דחייה', { exact: false }) as HTMLInputElement).disabled).toBe(true)
    expect((screen.getByLabelText('מותר להקדים', { exact: false }) as HTMLInputElement).disabled).toBe(true)
  })

  it('הגשה ופרויקט: תקופת הכנה, בלי ימים חסומים', async () => {
    renderForm()
    await screen.findByText('אירוע חדש')
    for (const t of ['הגשה', 'פרויקט']) {
      pick(t)
      expect(has('תחילת תקופת הכנה')).toBe(true)
      expect(has('ימים חסומים לפני')).toBe(false)
      expect(has('ניתן לבקש דחייה')).toBe(true)
    }
  })

  it('טיול ופעילות: בלי שדות דחייה', async () => {
    renderForm()
    await screen.findByText('אירוע חדש')
    for (const t of ['טיול', 'פעילות']) {
      pick(t)
      expect(has('ניתן לבקש דחייה')).toBe(false)
      expect(has('מותר להקדים')).toBe(false)
      expect(has('ימים חסומים לפני')).toBe(false)
      expect(has('שם המורה')).toBe(true)
    }
  })

  it('שדות חובה מסומנים, ושמירה בלי למלא אותם לא נשלחת לשרת', async () => {
    const fetchMock = renderForm()
    await screen.findByText('אירוע חדש')
    expect(screen.getAllByTitle('שדה חובה').length).toBeGreaterThanOrEqual(6)
    const before = fetchMock.mock.calls.length
    fireEvent.click(screen.getByRole('button', { name: 'בדיקה ופרסום' }))
    expect(await screen.findByText('חובה למלא שם או מקצוע')).toBeTruthy()
    expect(screen.getByText('חובה לבחור קבוצה')).toBeTruthy()
    expect(fetchMock.mock.calls.slice(before).some(([, init]) => init?.method === 'POST')).toBe(false)
  })

  it('מרכזת רגילה לא רואה "כל המוסד"', async () => {
    renderForm()
    await screen.findByText('אירוע חדש')
    pick('טיול')
    const options = screen.getAllByRole('option').map((o) => o.textContent)
    expect(options).toContain('חינוך מיוחד')
    expect(options).not.toContain('כל המוסד')
  })

  it('אחראית קודש: "כל המוסד" רק באירוע שאינו מבחן', async () => {
    auth.current = KODESH
    renderForm()
    await screen.findByText('אירוע חדש')
    expect(screen.getAllByRole('option').map((o) => o.textContent)).not.toContain('כל המוסד')
    pick('פעילות')
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toContain('כל המוסד')
  })

  it('מזכירה בוחרת "בשם מרכזת", והקבוצות הן של המרכזת שנבחרה', async () => {
    auth.current = SECRETARY
    renderForm()
    await screen.findByText('אירוע חדש')
    const owner = screen.getByLabelText('בשם מרכזת', { exact: false }) as HTMLSelectElement
    fireEvent.change(owner, { target: { value: '6' } })
    pick('פעילות')
    const options = screen.getAllByRole('option').map((o) => o.textContent)
    expect(options).toContain("שנה א' – כיתה 1")
    expect(options).toContain('כל המוסד')
  })
})

// FIX30 (#281): עריכה של אירוע קיים
const EDIT_EVENT = {
  id: 7, type: 'internal_exam', title: 'מבחן בדיקה', subject_id: 1, group_type: 'specialization', group_id: 3, date: '2099-03-03',
  time: '09:00', prep_start: null, duration_minutes: 60, teacher_name: '', description: '', internal_notes: '', fixed: false,
  blocked_before: 0, blocked_after: 0, postponable: true, max_postpone_days: null, allow_advance: false, max_advance_days: null,
  partial_class: false, status: 'draft', owner: { id: 5, name: 'מרים', phone: null }, participants: [],
}

function renderEdit(event: (url: string) => Response) {
  const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
  const fetchMock = vi.fn().mockImplementation(async (url: string) => {
    const u = String(url)
    if (u.includes('/basedata')) return ok(BASE)
    if (/\/events\/7$/.test(u)) return event(u)
    if (u.includes('load-map')) return ok({ month: '2099-03', students: 0, days: [] })
    return ok([])
  })
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/events/7/edit']}>
        <Routes><Route path="/events/:id/edit" element={<EventForm />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return fetchMock
}

describe('עריכת אירוע קיים', () => {
  it('מזכירה שעורכת אירוע של מרכזת רואה את הקבוצות והמקצועות של המרכזת האחראית', async () => {
    auth.current = SECRETARY
    renderEdit(() => new Response(JSON.stringify(EDIT_EVENT), { status: 200, headers: { 'content-type': 'application/json' } }))
    await screen.findByText('עריכת אירוע')
    expect(screen.queryByRole('option', { name: 'חינוך מיוחד' })).not.toBeNull()
    expect(screen.queryByRole('option', { name: 'לקויות למידה' })).not.toBeNull()
  })

  it('אירוע שלא נמצא (404): מוצגת השגיאה מהשרת ולא "טוען…" לתמיד', async () => {
    renderEdit(() => new Response(JSON.stringify({ code: 'not_found', message_he: 'האירוע לא נמצא', details: null }),
      { status: 404, headers: { 'content-type': 'application/json' } }))
    await waitFor(() => expect(screen.queryByText('האירוע לא נמצא')).not.toBeNull())
    expect(screen.queryByText('טוען…')).toBeNull()
  })

  it('אין הרשאה (403): מוצגת השגיאה מהשרת', async () => {
    renderEdit(() => new Response(JSON.stringify({ code: 'forbidden', message_he: 'אין הרשאה לאירוע הזה', details: null }),
      { status: 403, headers: { 'content-type': 'application/json' } }))
    await waitFor(() => expect(screen.queryByText('אין הרשאה לאירוע הזה')).not.toBeNull())
  })
})

describe('שכפול אירוע (?copy=)', () => {
  it('טופס אירוע חדש ממולא בפרטי האירוע, והתאריך ריק', async () => {
    const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
    const source = { ...EDIT_EVENT, time: '11:30', duration_minutes: 90, teacher_name: 'רחל', description: 'פרקים 1–3' }
    vi.stubGlobal('fetch', vi.fn().mockImplementation(async (url: string) => {
      const u = String(url)
      if (u.includes('/basedata')) return ok(BASE)
      if (/\/events\/7$/.test(u)) return ok(source)
      if (u.includes('load-map')) return ok({ month: '2099-03', students: 0, days: [] })
      return ok([])
    }))
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/events/new?copy=7']}><EventForm /></MemoryRouter>
      </QueryClientProvider>,
    )
    await screen.findByText('אירוע חדש')
    expect(screen.getByDisplayValue('מבחן בדיקה')).toBeTruthy()
    expect(screen.getByDisplayValue('11:30')).toBeTruthy()
    expect(screen.getByDisplayValue('1.5')).toBeTruthy()
    expect(screen.getByDisplayValue('רחל')).toBeTruthy()
    expect(screen.getByDisplayValue('פרקים 1–3')).toBeTruthy()
    expect((screen.getByRole('option', { name: 'חינוך מיוחד' }) as HTMLOptionElement).selected).toBe(true)
    expect((screen.getByRole('option', { name: 'לקויות למידה' }) as HTMLOptionElement).selected).toBe(true)
    expect(screen.queryByDisplayValue('2099-03-03')).toBeNull()
  })
})
