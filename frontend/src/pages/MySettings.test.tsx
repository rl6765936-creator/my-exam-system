// @vitest-environment jsdom
// ההגדרות שלי (U2 #185): המסך נבנה מהרשימה שהשרת מחזיר, ושולח רק את מה שהשתנה.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import MySettings, { MySecretaries, type PrefItem } from './MySettings'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const base = { help: '', choices: [], max_length: null, min: null, max: null }
const ITEMS: PrefItem[] = [
  { ...base, key: 'digest.times', label: 'שעת המייל היומי', group: 'המייל היומי', kind: 'weekday_times', value: { mon: '15:00' }, default: '22:00',
    weekdays: [{ value: 'sun', label: 'ראשון' }, { value: 'mon', label: 'שני' }] },
  { ...base, key: 'makeups.approval_mode', label: 'איך מאשרים בקשת השלמה', group: 'השלמות', kind: 'choice', value: 'requests', default: 'requests',
    choices: [{ value: 'requests', label: 'בקשות במערכת' }, { value: 'in_person', label: 'חובה להגיע אליי' }] },
  { ...base, key: 'makeups.voice_reminder', label: 'צינתוק לפני מבחן השלמה', group: 'השלמות', kind: 'bool', value: true, default: true },
  { ...base, key: 'subject.student_message', label: 'מסר קבוע לתלמידות המקצוע', group: 'המקצוע', kind: 'text', value: '', default: '', max_length: 1000 },
]

const NO_SEC = { secretary_ids: [], options: [] }

function renderPage() {
  const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async (url) => json(String(url).includes('/me/secretaries') ? NO_SEC : ITEMS))
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><MySettings /></ToastProvider></QueryClientProvider>)
  return fetchMock
}

describe('ההגדרות שלי', () => {
  it('מציג את ההגדרות לפי קבוצות, עם שעה לכל יום וברירת המחדל', async () => {
    renderPage()
    expect(await screen.findByText('המייל היומי')).toBeTruthy()
    expect((screen.getByLabelText('שני') as HTMLInputElement).value).toBe('15:00')
    expect((screen.getByLabelText('ראשון') as HTMLInputElement).value).toBe('')
    expect(screen.getByText(T.mySettings.defaultTime('22:00'))).toBeTruthy()
    expect((screen.getByRole('button', { name: T.mySettings.save }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('שולח לשרת רק את מה שהשתנה', async () => {
    const fetchMock = renderPage()
    await screen.findByText('המייל היומי')
    fireEvent.change(screen.getByLabelText('ראשון'), { target: { value: '14:30' } })
    fireEvent.click(screen.getByRole('tab', { name: 'השלמות' }))
    fireEvent.click(screen.getByRole('button', { name: 'חובה להגיע אליי' }))
    expect(screen.getByText(T.mySettings.inPersonHint)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: T.mySettings.save }))
    await waitFor(() => expect(fetchMock.mock.calls.some(([, i]) => i?.method === 'PUT')).toBe(true))
    const [, init] = fetchMock.mock.calls.find(([, i]) => i?.method === 'PUT')!
    expect(JSON.parse(String(init!.body))).toEqual({
      values: { 'digest.times': { sun: '14:30', mon: '15:00' }, 'makeups.approval_mode': 'in_person' },
    })
  })
})

describe('ההגדרה "אילו בקשות המזכירות רשאיות לאשר בשמי" (R2, #241)', () => {
  const MULTI: PrefItem = { ...base, key: 'secretary.approve_on_behalf', label: 'אילו בקשות המזכירות רשאיות לאשר בשמי', group: 'המזכירות',
    kind: 'multi', value: ['postpone'], default: [],
    choices: [{ value: 'conflict', label: 'התנגשות' }, { value: 'postpone', label: 'בקשת דחייה' }, { value: 'eligibility', label: 'זכאות' }] }

  it('מציג תיבת סימון לכל סוג, ושולח את הרשימה המעודכנת', async () => {
    const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async (url) => json(String(url).includes('/me/secretaries') ? NO_SEC : [MULTI]))
    vi.stubGlobal('fetch', fetchMock)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><ToastProvider><MySettings /></ToastProvider></QueryClientProvider>)
    expect(((await screen.findByLabelText('בקשת דחייה')) as HTMLInputElement).checked).toBe(true)
    expect((screen.getByLabelText('התנגשות') as HTMLInputElement).checked).toBe(false)
    fireEvent.click(screen.getByLabelText('התנגשות'))
    fireEvent.click(screen.getByRole('button', { name: T.mySettings.save }))
    await waitFor(() => expect(fetchMock.mock.calls.some(([, i]) => i?.method === 'PUT')).toBe(true))
    const [, init] = fetchMock.mock.calls.find(([, i]) => i?.method === 'PUT')!
    expect(JSON.parse(String(init!.body))).toEqual({ values: { 'secretary.approve_on_behalf': ['postpone', 'conflict'] } })
  })
})

describe('המזכירות שלי (U5, #412)', () => {
  it('מסמנת מזכירות ושולחת את הרשימה; בלי סימון – בלי מזכירה', async () => {
    const data = { secretary_ids: [3], options: [{ id: 3, full_name: 'שרה גבאי' }, { id: 6, full_name: 'אסתר זך' }] }
    const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () => json(data))
    vi.stubGlobal('fetch', fetchMock)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><ToastProvider><MySecretaries /></ToastProvider></QueryClientProvider>)
    expect(((await screen.findByLabelText('שרה גבאי')) as HTMLInputElement).checked).toBe(true)
    expect(screen.getByText(T.mySettings.secretariesHelp)).toBeTruthy()
    expect(screen.queryByRole('button', { name: T.mySettings.secretariesSave })).toBeNull()  // אין שינוי – אין כפתור
    fireEvent.click(screen.getByLabelText('שרה גבאי'))
    fireEvent.click(screen.getByLabelText('אסתר זך'))
    fireEvent.click(screen.getByRole('button', { name: T.mySettings.secretariesSave }))
    await waitFor(() => expect(fetchMock.mock.calls.some(([, i]) => i?.method === 'PUT')).toBe(true))
    const [url, init] = fetchMock.mock.calls.find(([, i]) => i?.method === 'PUT')!
    expect(String(url)).toContain('/me/secretaries')
    expect(JSON.parse(String(init!.body))).toEqual({ secretary_ids: [6] })
  })
})
