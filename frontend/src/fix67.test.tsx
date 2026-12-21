// @vitest-environment jsdom
// FIX67 (#350, סריקה 8): מסכי המרכזת והמזכירה מול מה שהשרת מחזיר ומתיר. בדיקות S8 נכשלו על הקוד שלפני התיקון.
import { act as rtlAct, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { T } from './texts'
import { ToastProvider } from './ui'
import EventPage from './pages/EventPage'
import EventForm from './pages/EventForm'
import Debts, { CloseDuty } from './pages/Debts'
import Postpones from './pages/Postpones'
import { entryBody, ResultActions, ResultsByIdCard } from './components/SessionResults'

const auth = vi.hoisted(() => ({ current: {} as { me: any; has: (...r: string[]) => boolean } }))
vi.mock('./auth', () => ({ useAuth: () => auth.current }))

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
const err = (status: number, message_he: string) => json({ code: 'error', message_he, details: null }, status)

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>
function stubFetch(h: Handler) {
  const f = vi.fn(async (url: string, init?: RequestInit) => h(String(url), init))
  vi.stubGlobal('fetch', f)
  return f
}

function wrap(node: React.ReactNode, path = '/', route = '*') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes><Route path={route} element={node} /><Route path="*" element={<div>אחר</div>} /></Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

const roles = (...mine: string[]) => (...r: string[]) => r.some((x) => mine.includes(x))

const EVENT = {
  id: 7, type: 'internal_exam', type_label: 'מבחן פנימי', title: 'מבחן בדיקה', subject_id: 1, subject: 'לקויות למידה',
  group_type: 'specialization', group_id: 3, group: 'חינוך מיוחד', date: '2099-03-03', time: '09:00', students_count: 1,
  blocked_before: 0, blocked_after: 0, fixed: false, status: 'published', status_label: 'פורסם',
  owner: { id: 5, name: 'מרים', phone: null }, full: true, can_manage: true, moved: false, source: 'manual',
  partial_class: false, prep_start: null, duration_minutes: 60, teacher_name: '', description: '', internal_notes: '',
  postponable: true, max_postpone_days: null, allow_advance: false, max_advance_days: null, typed_by: null,
  needs_attention: null, list_status: 'none', files: [], requests: [], notes: [],
  participants: [{ student_id: 11, name: 'רחל לוי', national_id: '123456789', home_class: 'א1', manually_excluded: false, origin: 'group', pending_add: false }],
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers() })

// ---------- ממצא 1: בקשת דחייה בשם תלמידה עם העילה "אחר" ----------
describe('S8-1 מסך האירוע: בקשת דחייה בשם תלמידה עם "אחר"', () => {
  beforeEach(() => {
    auth.current = { me: { id: 9, full_name: 'מזכירה', groups: [], subjects: [], postpone_reasons: ['מחלה', 'אחר'] }, has: roles('secretary') }
  })
  it('בחירת "אחר" פותחת שדה טקסט, והטקסט נשלח כ-reason_text', async () => {
    const f = stubFetch((url) => (url.includes('/me/postpone') ? err(400, 'יש לבחור עילה מהרשימה, או לכתוב סיבה') : json(EVENT)))
    wrap(<EventPage />, '/events/7?tab=students', '/events/:id')
    fireEvent.click(await screen.findByText(T.eventPage.postponeFor))
    const dlg = screen.getByRole('dialog')
    fireEvent.change(within(dlg).getByRole('combobox'), { target: { value: 'אחר' } })
    // השרת דוחה "אחר" בלי reason_text (services/postponements.clean_reason), ולכן צריך מקום לכתוב סיבה
    const text = within(dlg).queryAllByRole('textbox')[0] ?? null
    expect(text).not.toBeNull()
    fireEvent.change(text!, { target: { value: 'נסיעה לחו"ל' } })
    fireEvent.click(within(dlg).getByText(T.eventPage.send))
    await waitFor(() => expect(f.mock.calls.some(([u]) => String(u).includes('/me/postpone'))).toBe(true))
    const call = f.mock.calls.find(([u]) => String(u).includes('/me/postpone'))!
    expect(JSON.parse(String(call[1]!.body))).toMatchObject({ reason: 'אחר', reason_text: 'נסיעה לחו"ל' })
  })
})

// ---------- ממצא 2: תפקיד-על (עם תפקיד מרכזת) באירוע של מרכזת אחרת ----------
describe('S8-2 מסך האירוע: לשונית "נוכחות ותוצאות" למי שהשרת חוסם', () => {
  it('מרכזת עם תפקיד-על באירוע של מקצוע אחר לא רואה לשונית שמחזירה 403', async () => {
    auth.current = { me: { id: 20, full_name: 'שרה', groups: [], subjects: [] }, has: roles('coordinator', 'super_role') }
    stubFetch((url) => (url.includes('/results') ? err(403, 'מרכזת רואה רק מבחנים שלה') : url.includes('/makeup-form') ? json(null) : json({ ...EVENT, can_manage: false })))
    wrap(<EventPage />, '/events/7', '/events/:id')
    await screen.findByText('מבחן בדיקה')
    // routers/attendance._check: רק מזכירה, can_manage_event או מקצוע שלה. תפקיד-על לא מספיק
    expect(screen.queryByRole('button', { name: T.eventPage.tabAttendance })).toBeNull()
  })
})

// ---------- ממצא 3: כפתור העלאת טופס ההשלמה כשאין עדיין טופס ----------
describe('S8-3 מסך האירוע: העלאת טופס השלמה כשאין טופס', () => {
  it('מרכזת עם תפקיד-על, מחוץ לתחום, לא רואה כפתור העלאה שנכשל ב-403', async () => {
    auth.current = { me: { id: 20, full_name: 'שרה', groups: [], subjects: [] }, has: roles('coordinator', 'super_role') }
    stubFetch((url) => (url.includes('/makeup-form') ? json(null) : json({ ...EVENT, can_manage: false })))
    const { container } = wrap(<EventPage />, '/events/7?tab=files', '/events/:id')
    await screen.findByText(T.eventPage.makeupForm)
    // GET /events/{id}/makeup-form מחזיר null כשאין טופס, בלי can_upload, והלקוח מניח שמותר
    expect(container.querySelector('input[type=file][accept=".pdf,.docx"]')).toBeNull()
  })
})

// ---------- ממצא 4: חובה במבחן בלי מקצוע ----------
describe('S8-4 חובות: סגירה ידנית של חובה במבחן בלי מקצוע', () => {
  it('המרכזת בעלת המבחן רואה "סגירה ידנית" כשהשרת מתיר (can_close)', async () => {
    auth.current = { me: { id: 5, full_name: 'ברכה', groups: [], subjects: [] }, has: roles('coordinator') }
    const debt = {
      id: 3, student_id: 11, student: 'רחל לוי', national_id: '123456789', home_class: 'א1', student_status: 'active',
      event_id: 7, event: 'מבחן כיתתי', event_date: '2099-03-03', subject: null, reason: 'absent', reason_label: 'נעדרה',
      status: 'open', status_label: 'פתוחה', close_reason: null, active_request: null, requests: [],
      can_close: true, // in_coordinator_scope: בלי מקצוע – לפי בעלת האירוע (ומי שמחליפה אותה)
    }
    stubFetch((url) => (url.includes('/basedata') ? json({ subjects: [] }) : json([debt])))
    wrap(<Debts mine />)
    await screen.findByText('רחל לוי')
    expect(screen.queryByText(T.debts.manualClose)).not.toBeNull()
  })
})

// ---------- ממצא 5: הזנת תוצאות לפי ת"ז לתלמידה עם שני מבחנים באותו מועד ----------
describe('S8-5 תוצאות מועד השלמה לפי ת"ז', () => {
  it('אפשר לציין את המבחן (event_id), כמו שהשרת דורש כשיש לתלמידה כמה מבחנים במועד', () => {
    const b = entryBody([{ national_id: '123456789', result: 'passed', reason: '', event_id: 5 } as any])
    expect(b.items[0]).toMatchObject({ national_id: '123456789', event_id: 5 })
  })
})

// ---------- ממצא 6: לחיצה כפולה על כפתורי תוצאה וסגירת חובה ----------
describe('S8-6 לחיצה כפולה', () => {
  it('"עברה" בשורת נבחנת נשלח פעם אחת', async () => {
    auth.current = { me: { id: 9, groups: [], subjects: [] }, has: roles('secretary') }
    let release: () => void = () => {}
    const f = stubFetch(() => new Promise<Response>((res) => { release = () => res(json({ ok: true })) }))
    wrap(<ResultActions sessionId={4} open x={{ request_id: 8, student: 'רחל', status: 'placed' }} onDone={() => {}} />)
    const btn = screen.getByText(T.sessions.results.passed)
    fireEvent.click(btn); fireEvent.click(btn)
    await rtlAct(async () => { release() })
    expect(f).toHaveBeenCalledTimes(1)
  })
  it('"סגירת החוב" נשלחת פעם אחת', async () => {
    let release: () => void = () => {}
    const f = stubFetch(() => new Promise<Response>((res) => { release = () => res(json({ ok: true })) }))
    wrap(<CloseDuty d={{ id: 3, student: 'רחל' }} onClose={() => {}} onDone={() => {}} />)
    const btn = screen.getByText(T.debts.closeDuty)
    fireEvent.click(btn); fireEvent.click(btn)
    await rtlAct(async () => { release() })
    expect(f).toHaveBeenCalledTimes(1)
  })
})

// ---------- ממצא 7: דחיית בקשת דחייה שנכשלה מוחקת את הנימוק ----------
describe('S8-7 בקשות דחייה: דחייה שנכשלה', () => {
  it('כשהשרת מחזיר שגיאה, תיבת הנימוק נשארת פתוחה עם הטקסט', async () => {
    auth.current = { me: { id: 5, groups: [], subjects: [] }, has: roles('coordinator') }
    const row = { id: 2, student: 'רחל', event: 'מבחן', event_id: 7, event_date: '2099-03-03', reason: 'מחלה', reason_text: null,
      status: 'pending', status_label: 'ממתינה', decision_note: null, urgent: false, by_secretary: false, can_decide: true, secretary_can_approve: false }
    stubFetch((url, init) => (init?.method === 'POST' ? err(403, 'רק מרכזת המקצוע מחליטה על בקשת דחייה') : json([row])))
    wrap(<Postpones />)
    fireEvent.click(await screen.findByText(T.postponements.reject))
    const box = screen.getByRole('textbox')
    fireEvent.change(box, { target: { value: 'אין אפשרות' } })
    fireEvent.click(screen.getAllByText(T.postponements.reject).find((b) => b.className.includes('danger'))!)
    await screen.findByText('רק מרכזת המקצוע מחליטה על בקשת דחייה')
    expect((screen.queryByRole('textbox') as HTMLTextAreaElement | null)?.value).toBe('אין אפשרות')
  })
})

// ---------- ממצא 8: לוח העומס בעריכת אירוע שממתין לאישור ----------
describe('S8-8 טופס האירוע בעריכה: לוח העומס סופר את האירוע עצמו', () => {
  it('בקשת load-map בעריכה מוציאה את האירוע הנערך מהחישוב', async () => {
    auth.current = { me: { id: 5, full_name: 'מרים', groups: [{ group_type: 'specialization', group_id: 3, name: 'חינוך מיוחד' }], subjects: [{ id: 1, name: 'לקויות למידה' }] }, has: roles('coordinator') }
    const BASE = { coordinators: [{ id: 5, name: 'מרים', specialization_ids: [3], kodesh: false }], specializations: [{ id: 3, name: 'חינוך מיוחד' }], home_classes: [], subjects: [{ id: 1, name: 'לקויות למידה', coordinator_id: 5 }] }
    const f = stubFetch((url) => {
      if (url.includes('/basedata')) return json(BASE)
      if (url.includes('load-map')) return json({ month: '2099-03', students: 1, days: [] })
      if (url.includes('/events/7') && !url.includes('candidates')) return json({ ...EVENT, status: 'pending_approval', status_label: 'ממתין לאישור' })
      return json([])
    })
    wrap(<EventForm />, '/events/7/edit', '/events/:id/edit')
    await waitFor(() => expect(f.mock.calls.some(([u]) => String(u).includes('load-map'))).toBe(true))
    const urls = f.mock.calls.map(([u]) => String(u)).filter((u) => u.includes('load-map'))
    // אירוע "ממתין לאישור" נספר בעומס (clash.ACTIVE), ובלי החרגה התאריך שלו עצמו נצבע כהתנגשות
    expect(urls.some((u) => /[?&](exclude_event_id|event_id)=7\b/.test(u))).toBe(true)
  })
})

// ---------- הצד השני: מה שהשרת מתיר עדיין מוצג ----------
describe('FIX67: מה שמותר מוצג', () => {
  it('can_results ו-can_upload_form: הלשונית וכפתור ההעלאה מוצגים', async () => {
    auth.current = { me: { id: 5, full_name: 'מרים', groups: [], subjects: [] }, has: roles('coordinator') }
    stubFetch((url) => (url.includes('/makeup-form') ? json(null) : json({ ...EVENT, can_results: true, can_upload_form: true })))
    const { container } = wrap(<EventPage />, '/events/7?tab=files', '/events/:id')
    await screen.findByText(T.eventPage.makeupForm)
    expect(screen.queryByRole('button', { name: T.eventPage.tabAttendance })).not.toBeNull()
    expect(container.querySelector('input[type=file][accept=".pdf,.docx"]')).not.toBeNull()
  })
  it('בלי can_close אין "סגירה ידנית"', async () => {
    auth.current = { me: { id: 5, full_name: 'ברכה', groups: [], subjects: [{ id: 1, name: 'לקויות למידה' }] }, has: roles('coordinator') }
    const debt = { id: 3, student_id: 11, student: 'רחל לוי', national_id: '123456789', home_class: 'א1', student_status: 'active',
      event_id: 7, event: 'מבחן', event_date: '2099-03-03', subject: 'לקויות למידה', reason: 'absent', reason_label: 'נעדרה',
      status: 'open', status_label: 'פתוחה', close_reason: null, active_request: null, requests: [], can_close: false }
    stubFetch((url) => (url.includes('/basedata') ? json({ subjects: [] }) : json([debt])))
    wrap(<Debts mine />)
    await screen.findByText('רחל לוי')
    expect(screen.queryByText(T.debts.manualClose)).toBeNull()
  })
  it('הזנה לפי ת"ז במועד עם שני מבחנים: המבחן שנבחר נשלח כ-event_id', async () => {
    const f = stubFetch(() => json({ ok: true }))
    wrap(<ResultsByIdCard sessionId={4} open onDone={() => {}} events={[{ id: 5, title: 'מבחן א' }, { id: 6, title: 'מבחן ב' }]} />)
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '123456789' } })
    const [, exam] = screen.getAllByRole('combobox')
    fireEvent.change(exam, { target: { value: '6' } })
    fireEvent.click(screen.getByText(T.sessions.results.add))
    fireEvent.click(screen.getByText(T.sessions.results.saveAll(1)))
    await waitFor(() => expect(f).toHaveBeenCalledTimes(1))
    expect(JSON.parse(String(f.mock.calls[0][1]!.body)).items[0]).toMatchObject({ national_id: '123456789', event_id: 6 })
  })
  it('exclude_event_id נשלח רק כשיש אירוע נערך', async () => {
    const { loadMapUrl } = await import('./loadMap')
    expect(loadMapUrl('2099-03', { group: 'specialization:3' })).not.toContain('exclude_event_id')
    expect(loadMapUrl('2099-03', { group: 'specialization:3', excludeEventId: 7 })).toContain('exclude_event_id=7')
  })
})
