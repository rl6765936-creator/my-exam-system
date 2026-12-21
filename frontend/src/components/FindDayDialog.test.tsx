// @vitest-environment jsdom
// "מצאי לי יום" בטופס יצירת המבחן (U4, #409): פתיחת החלונית, הכרטיסים, "בחרי את היום" ממלא את הטופס,
// ומצב "אין יום פנוי" עם הטווח הבא.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { hebDate } from '../dates'
import EventForm from '../pages/EventForm'
import { T } from '../texts'

const auth = vi.hoisted(() => ({ current: {} as { me: any; has: (...r: string[]) => boolean } }))
vi.mock('../auth', () => ({ useAuth: () => auth.current }))

const COORD = {
  me: { id: 5, full_name: 'מרים', groups: [{ group_type: 'specialization', group_id: 3, name: 'חינוך מיוחד' }] },
  has: (...r: string[]) => r.includes('coordinator'),
}
const BASE = {
  coordinators: [{ id: 5, name: 'מרים', specialization_ids: [3], kodesh: false }], specializations: [{ id: 3, name: 'חינוך מיוחד' }],
  home_classes: [], subjects: [{ id: 1, name: 'לקויות למידה', coordinator_id: 5 }],
}
const F = T.findDay

const FOUND = {
  start: '2027-03-07', end: '2027-03-20', students: 12, no_day: false, next_period: null, time: '08:30',
  days: [
    { date: '2027-03-09', load: 0, level: 0, events: 0, week_exams: 0, reasons: ['closest', 'no_load', 'no_exam_this_week'] },
    { date: '2027-03-10', load: 0, level: 0, events: 0, week_exams: 1, reasons: ['no_load'] },
    { date: '2027-03-15', load: 4, level: 1, events: 1, week_exams: 0, reasons: ['low_load', 'no_exam_this_week'] },
  ],
}
const NONE = {
  start: '2027-03-07', end: '2027-03-13', students: 12, no_day: true, days: [], time: null,
  next_period: { start: '2027-03-14', end: '2027-03-20', date: '2027-03-14' },
}

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })

beforeEach(() => { auth.current = COORD })
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function renderForm(answers: unknown[]) {
  const sent: any[] = []
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (String(url).includes('/conflicts/find-day')) {
      sent.push(JSON.parse(String(init?.body)))
      return json(answers[Math.min(sent.length - 1, answers.length - 1)])
    }
    if (String(url).includes('/conflicts/check')) return json({ status: 'free', findings: [], alternatives: [] })
    if (String(url).includes('/conflicts/load-map')) return json({ month: '2027-03', students: 0, days: [] })
    return json(String(url).includes('/basedata') ? BASE : [])
  })
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(<QueryClientProvider client={qc}><MemoryRouter><EventForm /></MemoryRouter></QueryClientProvider>)
  return { sent, container: view.container }
}

async function openWithGroup() {
  await screen.findByText('אירוע חדש')
  const open = screen.getByRole('button', { name: F.open }) as HTMLButtonElement
  expect(open.disabled).toBe(true) // בלי קבוצה אי אפשר לחפש
  expect(screen.getByText(F.needGroup)).toBeTruthy()
  const group = screen.getAllByRole('combobox').find((s) => [...(s as HTMLSelectElement).options].some((o) => o.value === 'specialization:3'))!
  fireEvent.change(group, { target: { value: 'specialization:3' } })
  expect(open.disabled).toBe(false)
  fireEvent.click(open)
  return screen.getByRole('dialog', { name: F.title })
}

describe('מצאי לי יום', () => {
  it('החלונית נפתחת, החיפוש שולח את שדות הטופס ומה שנבחר, ומוצגים כרטיסים עם תאריך עברי והסבר', async () => {
    const { sent } = renderForm([FOUND])
    const dlg = await openWithGroup()
    fireEvent.click(within(dlg).getByRole('button', { name: F.periods.next_week }))
    fireEvent.click(within(dlg).getByLabelText(F.weekdays.mon))
    fireEvent.click(within(dlg).getByRole('button', { name: F.parts.morning }))
    fireEvent.click(within(dlg).getByRole('button', { name: F.search }))
    const cards = await within(dlg).findAllByTestId('find-day-card')
    expect(cards).toHaveLength(3)
    expect(sent[0]).toMatchObject({ type: 'internal_exam', group_type: 'specialization', group_id: 3, period: 'next_week',
      skip_weekdays: ['mon'], part_of_day: 'morning', exclude_event_id: null })
    expect(cards[0].textContent).toContain(hebDate('2027-03-09', true))
    expect(within(cards[0]).getByText(F.noClash)).toBeTruthy()
    expect(within(cards[0]).getByText(F.level[0])).toBeTruthy()
    expect(within(cards[0]).getByText(F.reasons.closest)).toBeTruthy()
    expect(within(cards[0]).getByText(F.reasons.no_exam_this_week)).toBeTruthy()
    expect(within(cards[1]).getByText(F.weekExams(1))).toBeTruthy()
    expect(within(cards[2]).getByText(F.level[1])).toBeTruthy()
    expect(within(cards[2]).getByText(F.events(1))).toBeTruthy()
    expect(within(dlg).getByRole('status').textContent).toContain(F.found(3))
  })

  it('"בחרי את היום" ממלא את התאריך והשעה בטופס וסוגר את החלונית', async () => {
    const { container } = renderForm([FOUND])
    const dlg = await openWithGroup()
    fireEvent.click(within(dlg).getByRole('button', { name: F.search }))
    const cards = await within(dlg).findAllByTestId('find-day-card')
    fireEvent.click(within(cards[1]).getByRole('button', { name: /בחרי את היום/ }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect((container.querySelector('input[type=date]') as HTMLInputElement).value).toBe('2027-03-10')
    expect((container.querySelector('input[type=time]') as HTMLInputElement).value).toBe('08:30')
  })

  it('אין יום פנוי: הודעה והטווח הבא, ולחיצה מחפשת בו', async () => {
    const { sent } = renderForm([NONE, FOUND])
    const dlg = await openWithGroup()
    fireEvent.click(within(dlg).getByRole('button', { name: F.search }))
    expect(await within(dlg).findByText(F.none)).toBeTruthy()
    expect(within(dlg).getByText(F.nextPeriod, { exact: false })).toBeTruthy()
    expect(within(dlg).queryAllByTestId('find-day-card')).toHaveLength(0)
    fireEvent.click(within(dlg).getByRole('button', { name: F.searchNext }))
    expect(await within(dlg).findAllByTestId('find-day-card')).toHaveLength(3)
    expect(sent[1]).toMatchObject({ period: 'custom', start: '2027-03-14', end: '2027-03-20' })
  })

  it('Escape סוגר את החלונית', async () => {
    renderForm([FOUND])
    const dlg = await openWithGroup()
    fireEvent.keyDown(dlg, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })
})
