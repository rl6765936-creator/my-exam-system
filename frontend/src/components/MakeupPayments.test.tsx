// @vitest-environment jsdom
// תשלום על השלמה במזכירות (החלטה 1690): הרשימה של המזכירה ("שולם" עם אישור, ביטול באותו יום), המצב אצל המרכזת
// והכרטיס של התלמידה עם ההודעה הבולטת (ונעלמת אחרי התשלום).
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { hebDate } from '../dates'
import StudentMakeups, { type DutyCard } from '../pages/student/StudentMakeups'
import { SecretaryTodayView, type TodayData } from '../pages/SecretaryToday'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { MakeupPaymentStatusView, UnpaidMakeups, type PaymentRow } from './MakeupPayments'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const P = T.makeupPayment
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const wrap = (ui: React.ReactNode) => (
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <ToastProvider><MemoryRouter>{ui}</MemoryRouter></ToastProvider>
  </QueryClientProvider>
)

const ROW: PaymentRow = {
  request_id: 5, student: 'אסתי כהן', subject: 'לקויות למידה', exam: 'מבחן לקויות', slot_date: '2027-01-10', slot_time: '14:30',
  due_date: '2027-01-05', days_left: 2, status: 'unpaid', paid_at: null, can_undo: false,
}

describe('הרשימה של המזכירה: אושרו וטרם שולמו', () => {
  it('שורה עם תלמידה, מבחן, יום ההשלמה, המועד האחרון בעברי וכמה ימים נותרו', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ rows: [ROW] })))
    render(wrap(<UnpaidMakeups />))
    const row = (await screen.findByText('אסתי כהן')).closest('tr')!
    expect(within(row).getByText(P.daysLeft(2))).toBeTruthy()
    expect(row.textContent).toContain(hebDate('2027-01-05'))
    expect(row.textContent).toContain(hebDate('2027-01-10'))
    expect(screen.getByRole('heading', { name: new RegExp(P.title) })).toBeTruthy()
  })

  it('"שולם" דורש אישור, ורק אחריו נשלחת הבקשה', async () => {
    const calls: { url: string; method?: string }[] = []
    let paid = false
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url: String(url), method: init?.method })
      if (init?.method === 'POST') { paid = true; return json({ ...ROW, status: 'paid', can_undo: true }) }
      return json({ rows: paid ? [] : [ROW] }) // אחרי "שולם" השרת כבר לא מחזיר אותה ברשימת הממתינות
    }))
    render(wrap(<UnpaidMakeups />))
    fireEvent.click(await screen.findByRole('button', { name: P.paid }))
    expect(calls.some((c) => c.method === 'POST')).toBe(false) // עוד לא נשלח: חלונית אישור
    const dlg = await screen.findByRole('dialog', { name: P.confirmTitle })
    expect(dlg.textContent).toContain('אסתי כהן')
    fireEvent.click(within(dlg).getByRole('button', { name: P.confirmYes }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/makeup-payments/5/paid'))).toBe(true))
    // אחרי "שולם" השורה נשארת עם ביטול סימון (באותו יום)
    expect(await screen.findByRole('button', { name: P.undo })).toBeTruthy()
  })

  it('"לא עכשיו" סוגר בלי לשלוח', async () => {
    const f = vi.fn(async (...args: [string, RequestInit?]) => json({ rows: [ROW], n: args.length }))
    vi.stubGlobal('fetch', f)
    render(wrap(<UnpaidMakeups />))
    fireEvent.click(await screen.findByRole('button', { name: P.paid }))
    fireEvent.click(screen.getByRole('button', { name: P.confirmNo }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(f.mock.calls.every((c) => c[1]?.method !== 'POST')).toBe(true)
  })

  it('רשימה ריקה והחלק יושב ב"מה מחכה לי היום"', () => {
    const data: TodayData = { total: 0, empty: true, sections: [] }
    vi.stubGlobal('fetch', vi.fn(async () => json({ rows: [] })))
    render(wrap(<SecretaryTodayView data={data} extra={<UnpaidMakeups />} />))
    return screen.findByText(P.empty)
  })
})

describe('המרכזת: מצב התשלום לקריאה בלבד', () => {
  it('תגית "ממתינה לתשלום" ו"שולם", בלי כפתורים', () => {
    const paid: PaymentRow = { ...ROW, request_id: 6, student: 'שרה לוי', status: 'paid', paid_at: '2027-01-03T10:00:00' }
    render(wrap(<MakeupPaymentStatusView rows={[ROW, paid]} />))
    expect(screen.getByText(P.chipPending)).toBeTruthy()
    expect(screen.getByText(P.chipPaid)).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('בלי שורות: לא מוצג כלום', () => {
    const { container } = render(wrap(<MakeupPaymentStatusView rows={[]} />))
    expect(container.textContent).toBe('')
  })
})

describe('התלמידה: ההודעה הבולטת בכרטיס ההשלמה', () => {
  const base = { event_date: '2026-12-01', reason: 'נעדרת', reason_code: 'absent', request_opened_at: '2026-12-10T09:00:00', attempts: 1 }
  const unpaid: DutyCard = {
    ...base, id: 11, subject: 'תכנות', event: 'תכנות', status: 'approved_unpaid', status_label: 'אושרה, ממתינה לתשלום במזכירות',
    next_action: 'unpaid', request_id: 51, needs_approval: true,
    slot: { id: 7, date: '2027-01-10', time: '14:30', pending: false, unpaid: true }, payment: { due_date: '2027-01-05', days_left: 2 },
  }
  const paid: DutyCard = {
    ...base, id: 11, subject: 'תכנות', event: 'תכנות', status: 'placed', status_label: 'שובצת', next_action: 'assigned', request_id: 51,
    needs_approval: true, slot: { id: 7, date: '2027-01-10', time: '14:30', pending: false, unpaid: false }, can_request_change: true,
  }
  const show = (card: DutyCard) => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ cards: [card], reasons: [], other_reason: 'אחר' })))
    render(wrap(<StudentMakeups />))
  }

  it('ההשלמה אושרה אבל עוד לא רשומה: הודעה עם המועד האחרון בתאריך עברי', async () => {
    show(unpaid)
    const note = await screen.findByTestId('unpaid-11')
    expect(note.getAttribute('role')).toBe('note')
    expect(note.textContent).toContain(P.noticeLead)
    expect(note.textContent).toContain(P.noticeBody)
    expect(note.textContent).toContain(`${P.payBy} `)
    expect(note.textContent).toContain(hebDate('2027-01-05', true))
    expect(note.textContent).toContain(P.daysLeft(2))
    expect(screen.getByText(P.chipUnpaid)).toBeTruthy()
    // לא מוצגת כשובצת, ואין צינתוק או החלפת יום עד התשלום
    expect(screen.queryByRole('button', { name: T.makeups.changeDay })).toBeNull()
    expect(screen.getByRole('button', { name: P.cancelUnpaid })).toBeTruthy()
  })

  it('אחרי שהמזכירה סימנה "שולם": ההודעה נעלמת וההשלמה מוצגת כרגיל', async () => {
    show(paid)
    expect(await screen.findByText('שובצת')).toBeTruthy()
    expect(screen.queryByTestId('unpaid-11')).toBeNull()
    expect(document.body.textContent).not.toContain(P.noticeLead)
    expect(screen.getByRole('button', { name: T.makeups.changeDay })).toBeTruthy()
  })
})
