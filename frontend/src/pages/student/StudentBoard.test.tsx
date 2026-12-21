// @vitest-environment jsdom
// הלוח של התלמידה (S1 #149, V5): לוח אחד – שבוע (רשימה, ברירת מחדל) או חודש עברי, דפדוף בשנת הלימודים,
// מרקר ומקרא, מועד השלמה כללי בעדינות, סינון לפי שיוך ותגית התמחות, תפריט הדפסה, וחלונית הפרטים.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AuthCtx } from '../../auth'
import type { BoardData, BoardItem } from './board'
import { canNext, canPrev, hebMonthRange, inTab, move } from './board'
import { EventDetails, StudentCalendar } from './StudentBoard'
import StudentHome from './StudentHome'
import boardCss from '../../design-board-v5.css?raw'
import { act } from '@testing-library/react'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

const YEAR = { start: '2026-09-01', end: '2027-08-31' }
const TODAY = '2027-01-14' // יום חמישי, ו׳ שבט תשפ״ז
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
const pickFilter = (label: string) => {
  fireEvent.click(screen.getByRole('button', { name: /^הצגה:/ }))
  fireEvent.click(screen.getByRole('menuitemradio', { name: label }))
}

describe('לוח שבועי וחודשי (090)', () => {
  it('ברירת המחדל שבועית: שורה לכל יום עם אירועים, והיום תמיד; שאר הימים בשורה אחת', () => {
    renderCalendar()
    const cells = weekCells()
    expect([...cells].map((c) => c.getAttribute('data-date'))).toEqual(['2027-01-13', '2027-01-14', '2027-01-15'])
    expect(within(cells[1] as HTMLElement).getByText('מבחן בתנ"ך')).toBeTruthy()
    expect(cells[1].className).toContain('today')
    expect(screen.getByTestId('week').textContent).toContain('בלי אירועיםראשון · שני · שלישי · שבת')
    expect(screen.queryByTestId('month')).toBeNull()
  })

  it('היום בלי אירועים מוצג תמיד, עם "אין אירועים היום"', () => {
    renderCalendar([])
    const cells = weekCells()
    expect(cells).toHaveLength(1)
    expect(cells[0].getAttribute('data-date')).toBe(TODAY)
    expect(cells[0].textContent).toContain('אין אירועים היום')
  })

  it('כותרת השבוע: עברי, ולועזי קטן לידו', () => {
    renderCalendar()
    expect(screen.getByTestId('period').textContent).toBe('ב׳–ח׳ שבט 10–16 בינואר 2027')
  })

  it('מעבר לחודש עברי ודפדוף קדימה ואחורה', () => {
    renderCalendar()
    fireEvent.click(screen.getByRole('tab', { name: 'חודש' }))
    expect(screen.getByTestId('month')).toBeTruthy()
    expect(screen.getByTestId('period').textContent).toBe('שבט תשפ״ז ינואר 2027 – פברואר 2027')
    fireEvent.click(screen.getByRole('button', { name: 'הבא' }))
    expect(screen.getByTestId('period').textContent).toBe('אדר א׳ תשפ״ז פברואר 2027 – מרץ 2027')
    fireEvent.click(screen.getByRole('button', { name: 'הקודם' }))
    fireEvent.click(screen.getByRole('button', { name: 'הקודם' }))
    expect(screen.getByTestId('period').textContent).toBe('טבת תשפ״ז דצמבר 2026 – ינואר 2027')
    fireEvent.click(screen.getByRole('tab', { name: 'שבוע' }))
    expect(screen.getByTestId('week')).toBeTruthy()
  })

  it('החודש העברי: ימים מחוץ לחודש עמומים, היום הראשון עם שם החודש, והיום מסומן', () => {
    renderCalendar()
    fireEvent.click(screen.getByRole('tab', { name: 'חודש' }))
    const month = screen.getByTestId('month')
    const cells = [...month.querySelectorAll('[data-date]')]
    expect(cells.length % 7).toBe(0)
    expect(cells[0].getAttribute('data-date')).toBe('2027-01-03') // ראשון שלפני א׳ שבט (9.1)
    expect(cells[0].className).toContain('out')
    const first = month.querySelector('[data-date="2027-01-09"]')!
    expect(first.textContent).toContain('א׳ שבט')
    expect(first.className).not.toContain('out')
    expect(month.querySelector('[data-date="2027-01-14"]')!.className).toContain('today')
    expect(month.querySelector('[data-date="2027-02-08"]')!.className).toContain('out') // א׳ אדר א׳
  })

  it('בתא של חודש: עד שני שבבים, ואחרי זה "+N" שפותח את השבוע של אותו יום', () => {
    const many = [1, 2, 3, 4].map((i) => ev({ id: 100 + i, title: `אירוע ${i}`, time: `0${i}:00` }))
    renderCalendar(many)
    fireEvent.click(screen.getByRole('tab', { name: 'חודש' }))
    expect(screen.getByText('01:00 אירוע 1')).toBeTruthy()
    expect(screen.getByText('02:00 אירוע 2')).toBeTruthy()
    expect(screen.queryByText(/אירוע 3/)).toBeNull()
    expect(screen.getByText('+2')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /עוד 2 אירועים/ }))
    expect(screen.getByTestId('week')).toBeTruthy()
    expect(screen.getByText('אירוע 4')).toBeTruthy()
  })

  it('שבוע בלי אירועים: כל הימים בשורה אחת', () => {
    renderCalendar()
    fireEvent.click(screen.getByRole('button', { name: 'הבא' }))
    fireEvent.click(screen.getByRole('button', { name: 'הבא' }))
    expect(weekCells()).toHaveLength(0)
    expect(screen.getByTestId('week').textContent).toContain('בלי אירועים')
  })

  it('"היום" מחזיר לשבוע הנוכחי', () => {
    renderCalendar()
    fireEvent.click(screen.getByRole('button', { name: 'הבא' }))
    fireEvent.click(screen.getByRole('button', { name: 'היום' }))
    expect(screen.getByTestId('period').textContent).toContain('ב׳–ח׳ שבט')
  })

  it('הדפדוף נעצר בגבולות שנת הלימודים', () => {
    renderCalendar([], '2026-09-01')
    expect((screen.getByRole('button', { name: 'הקודם' }) as HTMLButtonElement).disabled).toBe(true)
    expect(canPrev('week', '2026-09-08', YEAR)).toBe(true)
    expect(canNext('week', '2027-08-26', YEAR)).toBe(true) // השבוע 22.8–28.8; עוד יש שבוע עם 29–31.8
    expect(canNext('week', '2027-08-30', YEAR)).toBe(false)
    expect(canNext('month', '2027-08-10', YEAR)).toBe(false) // אלול נמשך אחרי סוף השנה
    expect(canNext('month', '2027-07-01', YEAR)).toBe(true)
    expect(move('month', '2027-08-10', 1, YEAR)).toBe('2027-08-31')
    expect(move('week', '2026-09-03', -1, YEAR)).toBe('2026-09-01')
    expect(hebMonthRange('2027-01-14')).toEqual(['2027-01-09', '2027-02-07'])
  })

  it('יום היום מחוץ לשנה – הלוח נפתח בגבול השנה', () => {
    renderCalendar([], '2027-09-15')
    expect((screen.getByRole('button', { name: 'הבא' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('period').textContent).toBe('כ״ו אב – ב׳ אלול 29 באוגוסט – 4 בספטמבר 2027')
  })
})

describe('הדפסה: שלוש אפשרויות', () => {
  it('בתפריט שלוש אפשרויות: השבוע המוצג, החודש העברי המוצג והלוח הכללי', () => {
    renderCalendar()
    fireEvent.click(screen.getByRole('button', { name: /הדפסה/ }))
    expect(screen.getAllByRole('menuitem').map((m) => m.textContent)).toEqual([
      'הדפסת השבוע המוצג10.1–16.1', 'הדפסת החודש העברי המוצגשבט תשפ״ז', 'הדפסת הלוח הכלליכל הקרוב',
    ])
  })

  it('בתצוגת חודש האפשרות הראשונה היא החודש, והשבוע הוא "הנוכחי"', () => {
    renderCalendar()
    fireEvent.click(screen.getByRole('tab', { name: 'חודש' }))
    fireEvent.click(screen.getByRole('button', { name: /הדפסה/ }))
    expect(screen.getAllByRole('menuitem').map((m) => m.textContent)).toEqual([
      'הדפסת החודש העברי המוצגשבט תשפ״ז', 'הדפסת השבוע הנוכחי10.1–16.1', 'הדפסת הלוח הכלליכל הקרוב',
    ])
  })

  async function printVia(label: RegExp) {
    const seen: { title: string; week: boolean; month: boolean; all: boolean }[] = []
    window.print = vi.fn(() => {
      seen.push({ title: document.title, week: !!screen.queryByTestId('week'), month: !!screen.queryByTestId('month'), all: !!screen.queryByTestId('print-all') })
    })
    fireEvent.click(screen.getByRole('button', { name: /הדפסה/ }))
    fireEvent.click(screen.getByRole('menuitem', { name: label }))
    await waitFor(() => expect(window.print).toHaveBeenCalledTimes(1))
    return seen[0]
  }

  it('הדפסת השבוע: כותרת העמוד אומרת מה מודפס, והתצוגה חוזרת אחר כך', async () => {
    renderCalendar()
    fireEvent.click(screen.getByRole('tab', { name: 'חודש' }))
    const seen = await printVia(/השבוע הנוכחי/)
    expect(seen.week).toBe(true)
    expect(seen.title).toBe('הלוח שלי – שבוע ב׳–ח׳ שבט (10–16 בינואר 2027)')
    await waitFor(() => expect(screen.getByTestId('month')).toBeTruthy())
  })

  it('הדפסת החודש העברי מתצוגת שבוע', async () => {
    renderCalendar()
    const seen = await printVia(/החודש העברי/)
    expect(seen.month).toBe(true)
    expect(seen.title).toContain('הלוח שלי – חודש שבט תשפ״ז')
    await waitFor(() => expect(screen.getByTestId('week')).toBeTruthy())
  })

  it('הדפסת הלוח הכללי: כל מה שמהיום והלאה, ובכותרת "כל הקרוב"', async () => {
    renderCalendar()
    const seen = await printVia(/הלוח הכללי/)
    expect(seen.all).toBe(true)
    expect(seen.title).toBe('הלוח שלי – הלוח הכללי (כל הקרוב)')
  })
})

describe('מרקר לכל סוג ומקרא (090)', () => {
  it('כל כותרת על מרקר בצבע הסוג, ובמקרא מדגם לכל צבע', () => {
    renderCalendar()
    const mark = (t: string) => screen.getByText(t).className
    expect(mark('מבחן בתנ"ך')).toContain('mkr-exam')
    expect(mark('פעילות בהתמחות')).toContain('mkr-act')
    expect(mark('אנטומיה - השלמה')).toContain('mkr-mine')
    const legend = screen.getByTestId('legend')
    for (const l of ['מבחן', 'ההשלמה שלי', 'הגשה', 'טיול ופעילות', 'מועד כללי']) expect(within(legend).getByText(l)).toBeTruthy()
    expect(legend.querySelectorAll('.v5-sw')).toHaveLength(5)
  })

  it('הגשה על מרקר סגול', () => {
    renderCalendar()
    fireEvent.click(screen.getByRole('button', { name: 'הבא' }))
    expect(screen.getByText('הגשה בשבוע הבא').className).toContain('mkr-sub')
  })

  it('שורת החובות: "אין חובות פתוחות"', () => {
    renderCalendar()
    expect(screen.getByTestId('duties-line').textContent).toBe('אין חובות פתוחות')
  })

  it('מועד השלמה כללי מוצג בעדינות, ומבחן השלמה שלי ככרטיס רגיל', () => {
    renderCalendar()
    const general = document.querySelector('[data-kind="makeup_general"]')!
    expect(general.className).toContain('soft')
    expect(general.className).not.toContain('ev')
    const mine = screen.getByText('אנטומיה - השלמה').closest('button')!
    expect(mine.getAttribute('data-kind')).toBe('makeup_mine')
    expect(mine.className).not.toContain('soft')
  })
})

describe('סינון "הצגה" (091)', () => {
  it('אפשרות לכל שיוך בתפריט ההצגה', () => {
    renderCalendar()
    fireEvent.click(screen.getByRole('button', { name: /^הצגה: כל הלוח שלי/ }))
    expect(screen.getAllByRole('menuitemradio').map((t) => t.textContent)).toEqual(['כל הלוח שלי', 'כיתה 1', 'חינוך מיוחד'])
  })

  it('סינון נכון בכל שיוך; חג ומועד השלמה כללי בכולם', () => {
    renderCalendar()
    pickFilter('כיתה 1')
    expect(screen.queryByText('פעילות בהתמחות')).toBeNull()
    expect(screen.getByText('מבחן בתנ"ך')).toBeTruthy()
    expect(screen.getByText(/ט"ו בשבט/)).toBeTruthy()
    pickFilter('חינוך מיוחד')
    expect(screen.queryByText('מבחן בתנ"ך')).toBeNull()
    expect(screen.getByText('פעילות בהתמחות')).toBeTruthy()
    expect(document.querySelector('[data-kind="makeup_general"]')).toBeTruthy()
    expect(inTab(ITEMS[2], SPEC) && inTab(ITEMS[3], HOME)).toBe(true)
  })

  it('ב"הכול" כל אירוע של התמחות מסומן בתגית, ובסינון להתמחות לא', () => {
    renderCalendar()
    const tags = screen.getAllByTestId('spec-tag')
    expect(tags).toHaveLength(1)
    expect(tags[0].textContent).toBe('חינוך מיוחד')
    expect(tags[0].closest('button')!.textContent).toContain('פעילות בהתמחות')
    pickFilter('חינוך מיוחד')
    expect(screen.queryByTestId('spec-tag')).toBeNull()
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

  function renderHome(board: (url: string) => unknown = () => BOARD) {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2027, 0, 14, 10))
    sessionStorage.setItem('updates_seen', '1')
    const fetchMock = vi.fn((url: string) => {
      const body = String(url).includes('/me/events/1') ? DETAIL : board(String(url))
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

  it('כותרת "הלוח שלי", שלום בשורת המשנה, ולוח אחד בלבד (בלי פס 7 הימים)', async () => {
    renderHome()
    expect(await screen.findByRole('heading', { level: 1, name: 'הלוח שלי' })).toBeTruthy()
    expect(document.body.textContent).toContain('שלום אסתי')
    expect(screen.queryByTestId('upcoming')).toBeNull()
    expect(screen.getAllByTestId('legend')).toHaveLength(1)
    expect(screen.getByRole('link', { name: 'ההשלמות שלי' })).toBeTruthy()
  })

  it('השלמה ממתינה לא נספרת ב"חדשים בלוח" ולא מוצגת', async () => {
    const pend = ev({ id: 'mk-9', kind: 'makeup_mine', type: 'makeup', title: 'השלמה ממתינה', pending: true, is_new: true })
    renderHome(() => ({ ...BOARD, items: [...ITEMS, pend] }))
    await screen.findByTestId('week')
    expect(document.body.textContent).not.toContain('חדשים בלוח')
    expect(document.body.textContent).not.toContain('אירוע חדש אחד בלוח')
    expect(screen.queryByText('השלמה ממתינה')).toBeNull()
  })

  it('חובות פתוחות מוצגות כקישור עם המספר', async () => {
    renderHome((u) => (u.includes('/me/duties') ? { cards: [{ id: 1 }, { id: 2 }] } : BOARD))
    const line = await screen.findByTestId('duties-line')
    await waitFor(() => expect(line.textContent).toBe('2 חובות פתוחות'))
    expect(within(line).getByRole('link').getAttribute('href')).toBe('/me/makeups')
  })

  it('לחיצה על אירוע בלוח פותחת חלונית עם הפרטים מהשרת', async () => {
    const fetchMock = renderHome()
    const week = await screen.findByTestId('week')
    fireEvent.click(within(week).getByText('מבחן בתנ"ך'))
    expect(await screen.findByText('מורה: המורה כץ')).toBeTruthy()
    expect(screen.getByRole('dialog').textContent).toContain('קבוצה: כיתה 1')
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('/me/events/1'))).toBe(true)
  })

  it('לחיצה על מועד השלמה כללי פותחת את פרטיו בלי פנייה לשרת', async () => {
    const fetchMock = renderHome()
    const week = await screen.findByTestId('week')
    const calls = fetchMock.mock.calls.length
    fireEvent.click(within(week).getByText(/מועד השלמה 14:00/))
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
    const week = screen.getByTestId('week')
    expect(within(week).getByText('חדש')).toBeTruthy()
    fireEvent.click(within(week).getByText('מבחן בתנ"ך'))
    expect(await screen.findByText('מורה: המורה כץ')).toBeTruthy()
    fireEvent.click(screen.getByLabelText('סגירה'))
    await waitFor(() => expect(screen.queryByText('אירוע חדש אחד בלוח')).toBeNull())
    expect(within(screen.getByTestId('week')).queryByText('חדש')).toBeNull()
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

  it('השלמה שממתינה לאישור המרכזת לא מופיעה בלוח (שבוע, חודש, הדפסה), ואחרי האישור היא מופיעה', async () => {
    const pend = ev({ id: 'mk-13', kind: 'makeup_mine', type: 'makeup', type_label: 'מבחן השלמה', title: 'השלמה ממתינה', pending: true })
    const { rerender } = render(<StudentCalendar items={[pend]} tabs={TABS} year={YEAR} today={TODAY} onOpen={vi.fn()} />)
    const again = (items: BoardItem[]) => rerender(<StudentCalendar items={items} tabs={TABS} year={YEAR} today={TODAY} onOpen={vi.fn()} />)
    expect(screen.queryByText('השלמה ממתינה')).toBeNull()
    expect(document.body.textContent).not.toContain('ממתין לאישור')
    fireEvent.click(screen.getByRole('tab', { name: 'חודש' }))
    expect(screen.queryByText(/השלמה ממתינה/)).toBeNull()
    window.print = vi.fn(() => { expect(screen.queryByTestId('print-all')!.textContent).not.toContain('השלמה ממתינה') })
    fireEvent.click(screen.getByRole('button', { name: /הדפסה/ }))
    fireEvent.click(screen.getByRole('menuitem', { name: /הלוח הכללי/ }))
    await waitFor(() => expect(window.print).toHaveBeenCalledTimes(1))
    again([{ ...pend, pending: false }])
    expect(screen.getByText(/השלמה ממתינה/)).toBeTruthy()
  })

  it('בחלונית הפרטים של אירוע שהוזז יש "הוזז" ולא תאריך קודם', () => {
    render(<EventDetails e={ev({ id: 12, title: 'מבחן שהוזז', moved: true })} />)
    expect(screen.getByText('הוזז')).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/במקור|היה אמור/)
  })
})

describe('זוהר לאירוע חדש או שהוזז (דקה)', () => {
  const items = [ev({ id: 21, title: 'מבחן חדש', is_new: true }), ev({ id: 22, title: 'מבחן שהוזז', moved: true, time: '10:00' }), ev({ id: 23, title: 'מבחן רגיל', time: '11:00' }),
    ev({ id: 24, title: 'חדש בשבוע הבא', is_new: true, date: '2027-01-20' })]

  it('הקלאס קיים בהתחלה רק על חדש והוזז, ומוסר אחרי 60 שניות; התגית נשארת', () => {
    vi.useFakeTimers()
    renderCalendar(items)
    const root = document.querySelector('section.v5')!
    expect(root.className).toContain('v5-glow')
    expect(screen.getByText('מבחן חדש').className).toContain('v5-fresh')
    expect(screen.getByText('מבחן שהוזז').className).toContain('v5-fresh')
    expect(screen.getByText('מבחן רגיל').className).not.toContain('v5-fresh')
    act(() => { vi.advanceTimersByTime(59_000) })
    expect(root.className).toContain('v5-glow')
    act(() => { vi.advanceTimersByTime(1_500) })
    expect(root.className).not.toContain('v5-glow')
    expect(screen.getByText('חדש')).toBeTruthy()
  })

  it('המעבר לשבוע או לחודש בתוך הדקה: האירועים החדשים בתצוגה החדשה עדיין זוהרים, ובחודש גם השבבים', () => {
    vi.useFakeTimers()
    renderCalendar(items)
    act(() => { vi.advanceTimersByTime(30_000) })
    fireEvent.click(screen.getByRole('button', { name: 'הבא' }))
    expect(screen.getByText('חדש בשבוע הבא').className).toContain('v5-fresh')
    fireEvent.click(screen.getByRole('tab', { name: 'חודש' }))
    expect(screen.getByText(/09:00 מבחן חדש/).closest('button')!.className).toContain('v5-fresh')
    act(() => { vi.advanceTimersByTime(30_500) })
    expect(document.querySelector('section.v5')!.className).not.toContain('v5-glow')
  })

  it('בהדפסה אין זוהר, ובתנועה מופחתת יש מסגרת קבועה בלי אנימציה', () => {
    const print = boardCss.slice(boardCss.lastIndexOf('@media print'))
    expect(print).toContain('.v5-fresh::after { display: none !important; }')
    const reduced = boardCss.slice(boardCss.indexOf('prefers-reduced-motion'))
    expect(reduced).toContain('animation: none')
    expect(reduced).toContain('border: 2px solid')
  })
})
