// @vitest-environment jsdom
// הלוח של התלמידה (S1 #149): לוח שבועי/חודשי עם דפדוף בשנת הלימודים, סמלים ומקרא, מועד השלמה כללי בעדינות,
// לשוניות עם סינון ותגית התמחות, פס 7 הימים הקרובים, וחלונית הפרטים.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AuthCtx } from '../../auth'
import type { BoardData, BoardItem } from './board'
import { canNext, canPrev, inTab, move, nextSevenDays } from './board'
import { EventDetails, StudentCalendar, UpcomingStrip } from './StudentBoard'
import StudentHome from './StudentHome'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

const YEAR = { start: '2026-09-01', end: '2027-08-31' }
const TODAY = '2027-01-14' // יום חמישי
const HOME = 'home_class-1'
const SPEC = 'specialization-4'
const TABS = [{ key: 'all', label: 'הכול' }, { key: HOME, label: 'כיתה 1' }, { key: SPEC, label: 'חינוך מיוחד' }]

const ev = (over: Partial<BoardItem>): BoardItem => ({
  id: 1, kind: 'event', type: 'internal_exam', type_label: 'מבחן פנימי', title: 'מבחן', date: TODAY, time: '09:00',
  group: 'כיתה 1', group_type: 'home_class', group_id: 1, tab: HOME, is_new: false, moved: false, pending: false, ...over,
})
const ITEMS: BoardItem[] = [
  ev({ id: 1, title: 'מבחן בתנ"ך' }),
  ev({ id: 2, title: 'פעילות בהתמחות', type: 'activity', type_label: 'פעילות', group: 'חינוך מיוחד',
    group_type: 'specialization', group_id: 4, tab: SPEC, specialization: 'חינוך מיוחד', time: '11:00' }),
  ev({ id: 'day-1', kind: 'holiday', type: 'holiday', type_label: 'חג', title: 'ט"ו בשבט', date: '2027-01-15', tab: null, time: null }),
  ev({ id: 'slot-3', kind: 'makeup_general', type: 'makeup_general', type_label: 'מועד השלמה', title: 'מועד השלמה: אנגלית',
    date: '2027-01-14', time: '14:00', tab: null, group: null }),
  ev({ id: 'mk-5', kind: 'makeup_mine', type: 'makeup', type_label: 'מבחן השלמה', title: 'אנטומיה - השלמה',
    date: '2027-01-13', time: '14:00' }),
  ev({ id: 6, title: 'הגשה בשבוע הבא', type: 'submission', type_label: 'הגשה', date: '2027-01-20' }),
  ev({ id: 7, title: 'מחוץ לשבוע', date: '2027-01-21' }),
]

function renderCalendar(items = ITEMS, today = TODAY) {
  const onOpen = vi.fn()
  render(<StudentCalendar items={items} tabs={TABS} year={YEAR} today={today} onOpen={onOpen} />)
  return onOpen
}
const weekCells = () => screen.getByTestId('week').querySelectorAll('[data-date]')

describe('לוח שבועי וחודשי (090)', () => {
  it('ברירת המחדל שבועית: 7 ימים מיום ראשון, והאירועים במקומם', () => {
    renderCalendar()
    const cells = weekCells()
    expect(cells).toHaveLength(7)
    expect(cells[0].getAttribute('data-date')).toBe('2027-01-10')
    expect(within(cells[4] as HTMLElement).getByText('מבחן בתנ"ך')).toBeTruthy()
    expect(screen.queryByTestId('month')).toBeNull()
  })

  it('מעבר לחודש ודפדוף קדימה ואחורה', () => {
    renderCalendar()
    fireEvent.click(screen.getByRole('button', { name: 'חודש' }))
    expect(screen.getByTestId('month')).toBeTruthy()
    expect(screen.getByTestId('period').textContent).toBe('טבת–שבט תשפ״ז ינואר 2027')
    fireEvent.click(screen.getByRole('button', { name: 'הבא' }))
    expect(screen.getByTestId('period').textContent).toBe('שבט–אדר א׳ תשפ״ז פברואר 2027')
    fireEvent.click(screen.getByRole('button', { name: 'הקודם' }))
    fireEvent.click(screen.getByRole('button', { name: 'הקודם' }))
    expect(screen.getByTestId('period').textContent).toBe('כסלו–טבת תשפ״ז דצמבר 2026')
    fireEvent.click(screen.getByRole('button', { name: 'שבוע' }))
    expect(screen.getByTestId('week')).toBeTruthy()
  })

  it('שבוע בלי אירועים מוצג כלוח ריק', () => {
    renderCalendar()
    fireEvent.click(screen.getByRole('button', { name: 'הבא' }))
    fireEvent.click(screen.getByRole('button', { name: 'הבא' }))
    const cells = weekCells()
    expect(cells).toHaveLength(7)
    cells.forEach((c) => expect(c.children).toHaveLength(0))
  })

  it('הדפדוף נעצר בגבולות שנת הלימודים', () => {
    renderCalendar([], '2026-09-01')
    expect((screen.getByRole('button', { name: 'הקודם' }) as HTMLButtonElement).disabled).toBe(true)
    expect(canPrev('week', '2026-09-08', YEAR)).toBe(true)
    expect(canNext('week', '2027-08-26', YEAR)).toBe(true) // השבוע 22.8–28.8; עוד יש שבוע עם 29–31.8
    expect(canNext('week', '2027-08-30', YEAR)).toBe(false)
    expect(canNext('month', '2027-08-01', YEAR)).toBe(false)
    expect(canNext('month', '2027-07-01', YEAR)).toBe(true)
    expect(move('month', '2027-08-10', 1, YEAR)).toBe('2027-08-31')
    expect(move('week', '2026-09-03', -1, YEAR)).toBe('2026-09-01')
  })

  it('יום היום מחוץ לשנה – הלוח נפתח בגבול השנה', () => {
    renderCalendar([], '2027-09-15')
    expect((screen.getByRole('button', { name: 'הבא' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('period').textContent).toBe('כ״ו אב – ב׳ אלול 29.8–4.9')
  })
})

describe('סמל לכל סוג ומקרא (090)', () => {
  it('בכל כרטיס יש סמל, ובמקרא יש סמל ושם לכל סוג', () => {
    renderCalendar()
    const card = screen.getByText('מבחן בתנ"ך').closest('button')!
    expect(card.querySelector('svg')).toBeTruthy()
    const legend = screen.getByTestId('legend')
    for (const l of ['מבחן פנימי', 'מבחן חיצוני', 'הגשה', 'פרויקט', 'טיול', 'פעילות', 'חג או חופשה', 'מבחן השלמה שלי', 'מועד השלמה כללי']) {
      const item = within(legend).getByText(l, { exact: false })
      expect(item.querySelector('svg') ?? item.parentElement!.querySelector('svg')).toBeTruthy()
    }
  })

  it('מועד השלמה כללי מוצג בעדינות, ומבחן השלמה שלי ככרטיס רגיל', () => {
    renderCalendar()
    const general = document.querySelector('[data-kind="makeup_general"]')!
    expect(general.className).toContain('soft')
    expect(general.className).not.toContain('ev')
    const mine = screen.getByText('אנטומיה - השלמה').closest('button')!
    expect(mine.className).toBe('ev')
  })
})

describe('לשוניות (091)', () => {
  it('לשונית לכל שיוך', () => {
    renderCalendar()
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['הכול', 'כיתה 1', 'חינוך מיוחד'])
  })

  it('סינון נכון בכל לשונית; חג ומועד השלמה כללי בכל הלשוניות', () => {
    renderCalendar()
    fireEvent.click(screen.getByRole('tab', { name: 'כיתה 1' }))
    expect(screen.queryByText('פעילות בהתמחות')).toBeNull()
    expect(screen.getByText('מבחן בתנ"ך')).toBeTruthy()
    expect(screen.getByText(/ט"ו בשבט/)).toBeTruthy()
    fireEvent.click(screen.getByRole('tab', { name: 'חינוך מיוחד' }))
    expect(screen.queryByText('מבחן בתנ"ך')).toBeNull()
    expect(screen.getByText('פעילות בהתמחות')).toBeTruthy()
    expect(document.querySelector('[data-kind="makeup_general"]')).toBeTruthy()
    expect(inTab(ITEMS[2], SPEC) && inTab(ITEMS[3], HOME)).toBe(true)
  })

  it('ב"הכול" כל אירוע של התמחות מסומן בתגית, ובלשונית ההתמחות לא', () => {
    renderCalendar()
    const tags = screen.getAllByTestId('spec-tag')
    expect(tags).toHaveLength(1)
    expect(tags[0].textContent).toBe('חינוך מיוחד')
    expect(tags[0].closest('button')!.textContent).toContain('פעילות בהתמחות')
    fireEvent.click(screen.getByRole('tab', { name: 'חינוך מיוחד' }))
    expect(screen.queryByTestId('spec-tag')).toBeNull()
  })
})

describe('פס 7 הימים הקרובים (092)', () => {
  it('מהיום ועד שישה ימים קדימה, כולל השבוע הבא, מכל המסגרות', () => {
    const onOpen = vi.fn()
    render(<UpcomingStrip items={ITEMS} today={TODAY} onOpen={onOpen} />)
    const days = screen.getByTestId('upcoming').querySelectorAll('[data-date]')
    expect([...days].map((d) => d.getAttribute('data-date'))).toEqual(nextSevenDays(TODAY))
    expect(days[0].textContent).toContain('היום')
    expect(screen.getByText('הגשה בשבוע הבא')).toBeTruthy() // 20.1 – כבר בשבוע הבא
    expect(screen.getByText('פעילות בהתמחות')).toBeTruthy()
    expect(screen.queryByText('מחוץ לשבוע')).toBeNull()
  })

  it('לחיצה על אירוע פותחת את פרטיו', () => {
    const onOpen = vi.fn()
    render(<UpcomingStrip items={ITEMS} today={TODAY} onOpen={onOpen} />)
    fireEvent.click(screen.getByText('מבחן בתנ"ך'))
    expect(onOpen).toHaveBeenCalledWith(ITEMS[0])
  })

  it('שבוע בלי פריטים: הודעה "אין אירועים בשבוע הקרוב"', () => {
    render(<UpcomingStrip items={[]} today={TODAY} onOpen={vi.fn()} />)
    expect(screen.getByText('אין אירועים בשבוע הקרוב')).toBeTruthy()
  })

  it('כשיש פריטים אין הודעת שבוע ריק', () => {
    render(<UpcomingStrip items={ITEMS} today={TODAY} onOpen={vi.fn()} />)
    expect(screen.queryByText('אין אירועים בשבוע הקרוב')).toBeNull()
  })
})

describe('חלונית פרטי אירוע (093)', () => {
  it('שם, תאריך, שעה וקבוצה תמיד; משך, מורה ותיאור רק אם מולאו', () => {
    render(<EventDetails e={ev({})} />)
    const box = screen.getByTestId('event-details')
    expect(box.textContent).toContain('ו׳ שבט תשפ״ז 14.1.27')
    expect(box.textContent).toContain('09:00')
    expect(box.textContent).toContain('קבוצה: כיתה 1')
    expect(box.textContent).not.toMatch(/משך|מורה:|תקופת עבודה/)
    cleanup()
    render(<EventDetails e={ev({ duration_minutes: 90, teacher_name: 'המורה לוי', description: 'פרקים א–ג' })} />)
    const full = screen.getByTestId('event-details').textContent!
    expect(full).toContain('משך: 90 דקות')
    expect(full).toContain('מורה: המורה לוי')
    expect(full).toContain('פרקים א–ג')
  })

  it('בפרויקט מוצגת תקופת העבודה', () => {
    render(<EventDetails e={ev({ type: 'project', type_label: 'פרויקט', date: '2027-02-10', work_period: { from: '2027-01-03', to: '2027-02-10' } })} />)
    expect(screen.getByText('תקופת עבודה: מ-כ״ד טבת (3.1) עד ג׳ אדר א׳ (10.2)')).toBeTruthy()
  })
})

describe('מסך הבית של התלמידה', () => {
  const BOARD: BoardData = { items: ITEMS, tabs: TABS, year: YEAR, student: { name: 'אסתי כהן', home_class: 'כיתה 1', specializations: ['חינוך מיוחד'] } }
  const DETAIL = { ...ITEMS[0], teacher_name: 'המורה כץ', postpone: null }

  function renderHome() {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2027, 0, 14, 10))
    sessionStorage.setItem('updates_seen', '1')
    const fetchMock = vi.fn((url: string) => {
      const body = String(url).includes('/me/events/1') ? DETAIL : BOARD
      return Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } }))
    })
    vi.stubGlobal('fetch', fetchMock)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const me = { full_name: 'אסתי כהן', roles: ['student'], postpone_reasons: [] }
    render(
      <QueryClientProvider client={qc}>
        <AuthCtx.Provider value={{ me } as never}>
          <MemoryRouter initialEntries={['/me']}><StudentHome /></MemoryRouter>
        </AuthCtx.Provider>
      </QueryClientProvider>,
    )
    return fetchMock
  }

  it('לחיצה על אירוע בפס פותחת חלונית עם הפרטים מהשרת', async () => {
    const fetchMock = renderHome()
    const strip = await screen.findByTestId('upcoming')
    fireEvent.click(within(strip).getByText('מבחן בתנ"ך'))
    expect(await screen.findByText('מורה: המורה כץ')).toBeTruthy()
    expect(screen.getByRole('dialog').textContent).toContain('קבוצה: כיתה 1')
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('/me/events/1'))).toBe(true)
  })

  it('לחיצה על מועד השלמה כללי פותחת את פרטיו בלי פנייה לשרת', async () => {
    const fetchMock = renderHome()
    const strip = await screen.findByTestId('upcoming')
    const calls = fetchMock.mock.calls.length
    fireEvent.click(within(strip).getByText(/מועד השלמה 14:00/))
    expect(screen.getByRole('dialog').textContent).toContain('מועד השלמה: אנגלית')
    expect(fetchMock.mock.calls.length).toBe(calls)
  })

  it('אחרי פתיחה וסגירה של אירוע חדש, התגית "חדש" והמונה נעלמים בלי רענון הדף (FIX39)', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2027, 0, 14, 10))
    sessionStorage.setItem('updates_seen', '1')
    // השרת מסמן seen_at בפתיחת האירוע, ומאז הלוח מחזיר אותו בלי is_new
    let seen = false
    const fetchMock = vi.fn((url: string) => {
      let body: unknown
      if (String(url).includes('/me/events/1')) {
        seen = true
        body = DETAIL
      } else {
        body = { ...BOARD, items: ITEMS.map((i) => (i.id === 1 ? { ...i, is_new: !seen } : i)) }
      }
      return Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } }))
    })
    vi.stubGlobal('fetch', fetchMock)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const me = { full_name: 'אסתי כהן', roles: ['student'], postpone_reasons: [] }
    render(
      <QueryClientProvider client={qc}>
        <AuthCtx.Provider value={{ me } as never}>
          <MemoryRouter initialEntries={['/me']}><StudentHome /></MemoryRouter>
        </AuthCtx.Provider>
      </QueryClientProvider>,
    )
    expect(await screen.findByText('אירוע חדש אחד בלוח')).toBeTruthy()
    const strip = screen.getByTestId('upcoming')
    expect(within(strip).getByText('חדש')).toBeTruthy()
    fireEvent.click(within(strip).getByText('מבחן בתנ"ך'))
    expect(await screen.findByText('מורה: המורה כץ')).toBeTruthy()
    fireEvent.click(screen.getByLabelText('סגירה'))
    await waitFor(() => expect(screen.queryByText('אירוע חדש אחד בלוח')).toBeNull())
    expect(within(screen.getByTestId('upcoming')).queryByText('חדש')).toBeNull()
  })
})

describe('תגיות "חדש" ו"הוזז" (S2 #168)', () => {
  it('אירוע חדש מסומן "חדש", אירוע שהוזז מסומן "הוזז", ובלי תאריך קודם בשום מקום', () => {
    const items = [ev({ id: 11, title: 'מבחן חדש', is_new: true }), ev({ id: 12, title: 'מבחן שהוזז', moved: true, time: '10:00' })]
    renderCalendar(items)
    const week = screen.getByTestId('week')
    expect(within(week).getByText('חדש')).toBeTruthy()
    expect(within(week).getByText('הוזז')).toBeTruthy()
    expect(week.textContent).not.toMatch(/במקור|קודם|היה/)
  })

  it('בחלונית הפרטים של אירוע שהוזז יש "הוזז" ולא תאריך קודם', () => {
    render(<EventDetails e={ev({ id: 12, title: 'מבחן שהוזז', moved: true })} />)
    expect(screen.getByText('הוזז')).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/במקור|היה אמור/)
  })
})
