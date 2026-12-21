// @vitest-environment jsdom
// ההשלמות שלי (M3, ומאז M4 #153): כרטיס לכל חובה פתוחה. "השלמה" = יום וסיבה בשלב אחד (החלטה 310),
// יום שממתין לאישור המרכזת מוצג באפור, יום מלא לא ניתן לבחירה (החלטה 313).
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../../texts'
import { ToastProvider } from '../../ui'
import StudentMakeups, { renewDialog, type DutyCard } from './StudentMakeups'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const M = T.makeups
const base = { event_date: '2026-12-01', reason: 'נעדרת', reason_code: 'absent', request_opened_at: null, request_id: null, attempts: 0 }
const CARDS: DutyCard[] = [
  { ...base, id: 1, subject: 'לקויות למידה', event: 'לקויות למידה', status: null, status_label: 'טרם הוגשה בקשה', next_action: 'request' },
  { ...base, id: 3, subject: 'שמואל', event: 'שמואל', status: 'awaiting_eligibility', status_label: 'ממתינה לאישור המרכזת',
    next_action: 'pending', attempts: 1, request_opened_at: '2026-12-10T09:00:00', request_id: 30, needs_approval: true,
    request_reason: 'מחלה', slot: { id: 7, date: '2027-01-10', time: '14:00', pending: true } },
  { ...base, id: 4, subject: 'הלכה', event: 'הלכה', reason: 'לא עברה', reason_code: 'failed',
    status: 'awaiting_session_choice', status_label: 'אפשר לבחור יום השלמה', next_action: 'pick', attempts: 1,
    request_opened_at: '2026-12-11T09:00:00', request_id: 40 },
  { ...base, id: 5, subject: 'דינים', event: 'דינים', status: null, status_label: 'נדחתה', next_action: null, attempts: 1,
    rejection_note: 'חסר אישור רפואי' },
]
const SLOTS = [
  { id: 7, date: '2027-01-10', time: '14:00', full: false },
  { id: 8, date: '2027-01-12', time: '14:00', full: true },
]

function setup() {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') return json({ status: 'awaiting_eligibility', result: 'pending' })
    if (String(url).includes('/slots')) return json(SLOTS)
    expect(String(url)).toContain('/me/duties')
    return json({ cards: CARDS, reasons: ['מחלה', 'אחר'], other_reason: 'אחר' })
  })
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><StudentMakeups /></ToastProvider></QueryClientProvider>)
  return fetchMock
}

describe('ההשלמות שלי', () => {
  it('כרטיס עם עילה, סטטוס בניסוח לתלמידה ותאריך פתיחת הבקשה', async () => {
    setup()
    expect(await screen.findByText('ממתינה לאישור המרכזת')).toBeTruthy()
    expect(screen.getByText('אפשר לבחור יום השלמה')).toBeTruthy()
    expect(screen.getAllByText(new RegExp(M.openedAt))).toHaveLength(2)
  })

  it('יום שממתין לאישור מוצג באפור עם הסיבה שנבחרה', async () => {
    setup()
    const slot = await screen.findByTestId('slot-3')
    expect(slot.className).toContain('faint') // באפור (צבע טקסט עם ניגודיות תקינה, לא שקיפות)
    expect(within(slot).getByText(M.pendingNote)).toBeTruthy()
    expect(screen.getByText(new RegExp(`${M.yourReason}: מחלה`))).toBeTruthy()
    expect(screen.getByRole('button', { name: M.withdrawRequest })).toBeTruthy()
  })

  it('הערת הדחייה מוצגת רק בכרטיס שהמרכזת בחרה להציג (FIX54)', async () => {
    setup()
    expect(await screen.findByText(`${M.rejectionNote}: חסר אישור רפואי`)).toBeTruthy()
    expect(screen.getAllByText(new RegExp(M.rejectionNote))).toHaveLength(1)
  })

  it('הפעולה הבאה משתנה לפי הסטטוס', async () => {
    setup()
    await screen.findByText('הלכה')
    expect(screen.getAllByRole('button', { name: M.requestBtn })).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: M.pick })).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: M.changeDay })).toHaveLength(1)
  })

  it('בקשה בשלב אחד: יום וסיבה; יום מלא לא ניתן לבחירה', async () => {
    const fetchMock = setup()
    fireEvent.click(await screen.findByRole('button', { name: M.requestBtn }))
    const full = await screen.findByRole('button', { name: new RegExp(M.dayFull) })
    expect((full as HTMLButtonElement).disabled).toBe(true)
    const send = screen.getByRole('button', { name: M.sendRequest }) as HTMLButtonElement
    fireEvent.click(screen.getAllByRole('button', { name: /14:00/ }).find((b) => !(b as HTMLButtonElement).disabled)!)
    expect(send.disabled).toBe(true) // עוד אין סיבה
    fireEvent.click(screen.getByRole('button', { name: 'אחר' })) // הסיבות הן צ'יפים (UI6)
    expect(send.disabled).toBe(true) // "אחר" בלי טקסט
    fireEvent.change(screen.getByLabelText(M.otherNeedsText), { target: { value: 'חתונה של אחי' } }) // אחרי "אחר" השם הנגיש מתעדכן לתווית הגלויה (FIX72)
    expect(send.disabled).toBe(false)
    fireEvent.click(send)
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => c[1]?.method === 'POST')).toBe(true))
    const call = fetchMock.mock.calls.find((c) => c[1]?.method === 'POST')!
    expect(String(call[0])).toContain('/me/makeups/1/request')
    expect(JSON.parse(String(call[1]!.body))).toEqual({ slot_id: 7, reason: 'אחר', reason_text: 'חתונה של אחי' })
  })
})

describe('הקישור מההתראה על תוצאת השלמה (M5, #158)', () => {
  it('"לא עברה": ?renew פותח בקשה לאותה חובה', () => {
    expect(renewDialog(CARDS, '?renew=1')).toEqual({ card: CARDS[0], mode: 'request' })
  })

  it('"לא הגיעה": ?renew פותח בחירת יום, כי הזכאות בתוקף', () => {
    expect(renewDialog(CARDS, '?renew=4')).toEqual({ card: CARDS[2], mode: 'pick' })
  })

  it('חובה עם בקשה פעילה, חובה שנסגרה או בלי הפרמטר: לא נפתח כלום', () => {
    expect(renewDialog(CARDS, '?renew=3')).toBeNull()
    expect(renewDialog(CARDS, '?renew=99')).toBeNull()
    expect(renewDialog(CARDS, '')).toBeNull()
  })

  it('המסך נפתח על בקשה חדשה כשמגיעים מההתראה', async () => {
    window.history.pushState({}, '', '/me/makeups?renew=1')
    setup()
    expect(await screen.findByText(M.requestTitle('לקויות למידה'))).toBeTruthy()
    window.history.pushState({}, '', '/')
  })

  it('אין ציון בכרטיסי התלמידה', async () => {
    setup()
    await screen.findByText('ממתינה לאישור המרכזת')
    expect(document.body.textContent).not.toMatch(/ציון|grade/)
  })
})

describe('חזרה ליום המקורי של מבחן קודש (C2, #166)', () => {
  it('הכפתור מופיע רק כשהשעות מאפשרות, ושולח לנקודה הנכונה', async () => {
    const card: DutyCard = { ...base, id: 7, subject: 'השקפה', event: 'השקפה', reason: 'דחייה מאושרת', reason_code: 'postponement_approved',
      status: 'awaiting_session_choice', status_label: 'אפשר לבחור מועד', next_action: 'pick', can_return_to_original: true }
    const plain: DutyCard = { ...card, id: 8, subject: 'הלכה', event: 'הלכה', can_return_to_original: false }
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      if (init?.method === 'POST') return json({ ok: true })
      return json({ cards: [card, plain], call_options: [] })
    })
    vi.stubGlobal('fetch', fetchMock)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><ToastProvider><StudentMakeups /></ToastProvider></QueryClientProvider>)
    const btns = await screen.findAllByRole('button', { name: T.makeups.returnToOriginal })
    expect(btns).toHaveLength(1)
    fireEvent.click(btns[0])
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, i]) => String(u).endsWith('/me/makeups/7/return-to-original') && (i as RequestInit)?.method === 'POST')).toBe(true))
  })
})
