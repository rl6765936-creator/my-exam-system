// @vitest-environment jsdom
// צינתוקים לפני השלמה (M6, #159): כרטיס לכל שיחה, כפתור ביטול נגיש רק במה שאפשר לבטל, ולא לכל תפקיד.
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { canAccess } from '../access'
import type { Me } from '../auth'
import { T } from '../texts'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { CallsList, YearEndSettings, type VoiceCallOut } from './Calls'

afterEach(cleanup)

const call = (over: Partial<VoiceCallOut> = {}): VoiceCallOut => ({
  id: 7, student: 'שרה כהן', send_date: '2027-01-10', morning: false, kind: 'reminder', status: 'planned', error: null, can_cancel: true,
  items: [{ id: 1, event: 'מבחן תנ"ך', subject: 'תנ"ך', slot_date: '2027-01-11', slot_time: '10:00', cancelled: false, mine: true }], ...over,
})

describe('רשימת הצינתוקים', () => {
  it('מציגה כרטיס לכל שיחה עם התלמידה, המבחן והשעה', () => {
    render(<CallsList calls={[call()]} onCancel={() => {}} />)
    expect(screen.getByText('שרה כהן')).toBeTruthy()
    expect(screen.getByText(/מבחן תנ"ך/)).toBeTruthy()
    expect(screen.getByText(new RegExp(T.voiceCalls.afternoon))).toBeTruthy()
  })

  it('מציגה את שעת השליחה בפועל (מוצאי שבת, FIX37)', () => {
    render(<CallsList calls={[call({ send_date: '2027-01-09', send_time: '21:00' })]} onCancel={() => {}} />)
    expect(screen.getByText(new RegExp(T.voiceCalls.atTime('21:00')))).toBeTruthy()
  })

  it('כפתור הביטול נגיש (שם עם שם התלמידה) וקורא ל-onCancel עם השיחה', () => {
    const onCancel = vi.fn()
    render(<CallsList calls={[call()]} onCancel={onCancel} />)
    fireEvent.click(screen.getByRole('button', { name: T.voiceCalls.cancelFor('שרה כהן') }))
    expect(onCancel).toHaveBeenCalledWith(expect.objectContaining({ id: 7 }))
  })

  it('בלי כפתור לשיחה שאי אפשר לבטל (מזכירה, או שכבר יצאה)', () => {
    render(<CallsList calls={[call({ can_cancel: false, status: 'sent' })]} onCancel={() => {}} />)
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.getByText(T.voiceCalls.status.sent)).toBeTruthy()
  })

  it('מבחן שבוטל מסומן, ושיחה ריקה מציגה הודעה', () => {
    const c = call({ items: [{ id: 1, event: 'מבחן א', subject: null, slot_date: null, slot_time: null, cancelled: true, mine: true }] })
    render(<CallsList calls={[c]} onCancel={() => {}} />)
    expect(screen.getByText(T.voiceCalls.cancelledTag)).toBeTruthy()
    cleanup()
    render(<CallsList calls={[]} onCancel={() => {}} />)
    expect(screen.getByText(T.voiceCalls.empty)).toBeTruthy()
  })
})

describe('הרשאות המסך', () => {
  const me = (r: string) => ({ roles: [r] }) as unknown as Me
  it('מרכזת ומזכירות רואות, תלמידה לא', () => {
    expect(canAccess(me('coordinator'), '/coordinator/calls')).toBe(true)
    expect(canAccess(me('secretary'), '/secretary/calls')).toBe(true)
    expect(canAccess(me('student'), '/coordinator/calls')).toBe(false)
    expect(canAccess(me('student'), '/secretary/calls')).toBe(false)
  })
})

// FIX36 (#289, ט62): המזכירה קובעת מתי יוצא צינתוק סוף השנה
describe('צינתוק סוף השנה – הגדרות למזכירה', () => {
  const item = (key: string, kind: string, value: unknown, label: string) => ({
    key, kind, value, label, default: value, group: 'צינתוק', source: 'החלטה 726', min: 0, max: 30, nullable: false,
    choices: [], updated_at: null, updated_by: null,
  })
  const renderWith = (items: unknown[]) => {
    const fetchMock = vi.fn().mockImplementation(async () =>
      new Response(JSON.stringify(items), { status: 200, headers: { 'content-type': 'application/json' } }))
    vi.stubGlobal('fetch', fetchMock)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><YearEndSettings /></QueryClientProvider>)
    return fetchMock
  }
  afterEach(() => vi.unstubAllGlobals())

  it('מציגה את שתי ההגדרות של צינתוק סוף השנה, עם כפתור שמירה', async () => {
    const f = renderWith([
      item('voice.year_end_enabled', 'bool', true, 'צינתוק סוף שנה'),
      item('voice.year_end_school_days_before', 'int', 3, 'כמה ימי לימודים לפני סוף השנה'),
    ])
    expect(await screen.findByText(T.voiceCalls.yearEndTitle)).toBeTruthy()
    expect(screen.getByText('צינתוק סוף שנה')).toBeTruthy()
    expect(screen.getByText('כמה ימי לימודים לפני סוף השנה')).toBeTruthy()
    expect(screen.getAllByRole('button', { name: T.systemSettings.save })).toHaveLength(2)
    expect(String(f.mock.calls[0][0])).toContain('/settings')
  })

  it('בלי ההגדרות (השרת לא החזיר) – לא מוצג כלום', async () => {
    const f = renderWith([])
    await vi.waitFor(() => expect(f).toHaveBeenCalled())
    expect(screen.queryByText(T.voiceCalls.yearEndTitle)).toBeNull()
  })
})
