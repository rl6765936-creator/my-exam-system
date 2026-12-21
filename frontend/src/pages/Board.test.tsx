// @vitest-environment jsdom
// הלוח המרכזי לצוות (E5 #151): אירועים עם מספר תלמידות, מועדי השלמה בנפרד, עומס לפי בחירה, סינונים ופרטי אירוע בלחיצה.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Board from './Board'

const auth = vi.hoisted(() => ({ current: {} as any }))
vi.mock('../auth', () => ({ useAuth: () => auth.current }))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const COORD = { me: { id: 5, full_name: 'מרים', settings: { board_view: 'week' } }, has: (...r: string[]) => r.includes('coordinator') }
const SEC = { me: { id: 9, full_name: 'שרה', settings: {} }, has: (...r: string[]) => r.includes('secretary') }

const DAY = '2027-03-08' // יום שני
const EVENT = {
  id: 7, type: 'internal_exam', type_label: 'מבחן פנימי', title: 'מבחן בלקויות למידה', subject: null, date: DAY, time: '09:00',
  duration_minutes: 90, group_type: 'specialization', group_id: 3, group: 'חינוך מיוחד', color: null, status: 'published',
  status_label: 'מפורסם', students_count: 12, partial_class: true, owner: { id: 5, name: 'מרים' }, moved: false, fixed: false, blocked_before: 0, blocked_after: 0,
}
const BOARD = {
  events: [EVENT],
  makeup_sessions: [{ id: 4, date: DAY, time: '14:00', status: 'published', subjects: ['אנגלית'], students: 3 }],
  holidays: [{ date: '2027-03-10', name: 'פורים', type: 'holiday' }],
  load: { [DAY]: { score: 8, level: 3 } },
}
const BASE = {
  home_classes: [{ id: 1, name: 'כיתה א' }], specializations: [{ id: 3, name: 'חינוך מיוחד' }], subjects: [],
  coordinators: [{ id: 5, name: 'מרים' }, { id: 6, name: 'חנה' }],
}

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>
}

function renderBoard(who: any) {
  auth.current = who
  const fetchMock = vi.fn().mockImplementation((url: string) => {
    const body = String(url).includes('/basedata') ? BASE : BOARD
    return Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } }))
  })
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/board?date=${DAY}`]}>
        <Routes>
          <Route path="/board" element={<Board />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return fetchMock
}

const centralCalls = (f: ReturnType<typeof vi.fn>) => f.mock.calls.map((c) => String(c[0])).filter((u) => u.includes('/calendar/central'))

describe('הלוח המרכזי', () => {
  it('קורא ל-/calendar/central עם עומס, ומציג אירוע עם מספר התלמידות ומועד השלמה בנפרד', async () => {
    const f = renderBoard(COORD)
    expect(await screen.findByText('מבחן בלקויות למידה')).toBeTruthy()
    const url = centralCalls(f)[0]
    expect(url).toContain('start=2027-03-07')
    expect(url).toContain('with_load=true')
    expect(screen.getByLabelText(/12 תלמידות/)).toBeTruthy()
    expect(screen.getByText(/חינוך מיוחד \(לחלק מהכיתה\)/)).toBeTruthy()
    expect(screen.getByText(/מועד השלמה 14:00/)).toBeTruthy()
    expect(screen.getByText('פורים')).toBeTruthy()
    expect(screen.getByTitle('עומס כבד · ניקוד 8')).toBeTruthy()
  })

  it('אפשר להסתיר את העומס', async () => {
    const f = renderBoard(SEC)
    await screen.findByText('מבחן בלקויות למידה')
    fireEvent.click(screen.getByLabelText('הצגת עומס'))
    await waitFor(() => expect(centralCalls(f).some((u) => u.includes('with_load=false'))).toBe(true))
    expect(screen.queryByTitle('עומס כבד · ניקוד 8')).toBeNull()
  })

  it('סינון לפי סוג, קבוצה ומרכזת נשלח לשרת', async () => {
    const f = renderBoard(SEC)
    await screen.findByText('מבחן בלקויות למידה')
    await screen.findByRole('option', { name: 'חנה' })
    fireEvent.change(screen.getByLabelText('מרכזת'), { target: { value: '6' } })
    fireEvent.change(screen.getByLabelText('סוג'), { target: { value: 'trip' } })
    fireEvent.change(screen.getByLabelText('קבוצה'), { target: { value: 'specialization:3' } })
    await waitFor(() => {
      const last = centralCalls(f).at(-1)!
      expect(last).toContain('owner_id=6')
      expect(last).toContain('type=trip')
      expect(last).toContain('group_type=specialization')
      expect(last).toContain('group_id=3')
    })
  })

  it('למרכזת יש טווח "המבחנים שלי", ולמזכירה אין', async () => {
    const f = renderBoard(COORD)
    fireEvent.click(await screen.findByRole('button', { name: 'המבחנים שלי' }))
    await waitFor(() => expect(centralCalls(f).at(-1)).toContain('scope=mine'))
    cleanup()
    renderBoard(SEC)
    await screen.findByText('מבחן בלקויות למידה')
    expect(screen.queryByRole('button', { name: 'המבחנים שלי' })).toBeNull()
  })

  it('לחיצה על אירוע פותחת את פרטיו, ועל מועד השלמה – את המועד', async () => {
    renderBoard(SEC)
    fireEvent.click(await screen.findByText('מבחן בלקויות למידה'))
    expect(screen.getByTestId('where').textContent).toBe('/events/7')
    cleanup()
    renderBoard(SEC)
    fireEvent.click(await screen.findByText(/מועד השלמה 14:00/))
    expect(screen.getByTestId('where').textContent).toBe('/slots/4')
  })
})

describe('הלוח המרכזי: חודש בנקודות', () => {
  it('חודש מציג נקודות לפי סוג, ולחיצה על יום פותחת פרטים עם קישור לאירוע', async () => {
    renderBoard({ ...SEC, me: { id: 9, full_name: 'שרה', settings: { board_view: 'month' } } })
    expect(await screen.findByText('מקרא הנקודות')).toBeTruthy()
    const cell = document.querySelector(`button[data-date="${DAY}"]`) as HTMLElement
    expect(cell.closest('.st-md')!.querySelectorAll('.st-ldot')).toHaveLength(2) // אירוע + מועד השלמה
    // כל נקודה היא כפתור בפני עצמו: לחיצה על נקודת האירוע פותחת אותו ישירות
    fireEvent.click(cell.closest('.st-md')!.querySelector('button.st-dotbtn[aria-label^="מבחן בלקויות למידה"]') as HTMLElement)
    expect(screen.getByTestId('where').textContent).toBe('/events/7')
  })

  it('לחיצה על היום (לא על נקודה) פותחת את פרטי היום', async () => {
    renderBoard({ ...SEC, me: { id: 9, full_name: 'שרה', settings: { board_view: 'month' } } })
    await screen.findByText('מקרא הנקודות')
    const cell = document.querySelector(`button[data-date="${DAY}"]`) as HTMLElement
    fireEvent.click(cell)
    fireEvent.click(await screen.findByText('מבחן בלקויות למידה'))
    expect(screen.getByTestId('where').textContent).toBe('/events/7')
  })
})
