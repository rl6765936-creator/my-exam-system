// @vitest-environment jsdom
// ניהול כיתות אם (U11, #452): הטבלה, הוספה ועריכה, מחיקה חסומה עם הסיבה, והרשאות המסך.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { canAccess } from '../access'
import type { Me } from '../auth'
import StaffNav from '../components/StaffNav'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import HomeClasses, { HomeClassesTable, parseYear, type HomeClassRow } from './HomeClasses'

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

const row = (over: Partial<HomeClassRow> = {}): HomeClassRow => ({
  id: 4, name: 'כיתה 1', graduation_year: 2028, student_count: 0, event_count: 0, delete_block: null, ...over,
})

const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { 'content-type': 'application/json' } })

function mount(rows: HomeClassRow[], onWrite: (method: string, url: string, body: any) => unknown = () => ({ ok: true })) {
  const calls: { method: string; url: string; body: any }[] = []
  vi.stubGlobal('fetch', vi.fn(async (u: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    if (method === 'GET') return json(rows)
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ method, url: String(u), body })
    return json(onWrite(method, String(u), body))
  }))
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><MemoryRouter><HomeClasses /></MemoryRouter></ToastProvider></QueryClientProvider>)
  return calls
}

describe('טבלת הכיתות', () => {
  it('מציגה שם, שנת סיום ומספר התלמידות; בלי שנה – "ללא"', () => {
    render(<HomeClassesTable rows={[row({ student_count: 12 }), row({ id: 5, name: 'כיתה 2', graduation_year: null })]} onEdit={() => {}} onDelete={() => {}} />)
    expect(screen.getByText('כיתה 1')).toBeTruthy()
    expect(screen.getByText('2028')).toBeTruthy()
    expect(screen.getByText('12')).toBeTruthy()
    expect(screen.getByText(T.homeClasses.noYear)).toBeTruthy()
  })

  it('בלי כיתות – הודעה איך מתחילים', () => {
    render(<HomeClassesTable rows={[]} onEdit={() => {}} onDelete={() => {}} />)
    expect(screen.getByText(T.homeClasses.empty)).toBeTruthy()
  })
})

describe('שנת סיום בטופס', () => {
  it('ריק = בלי שנה, ארבע ספרות = שנה, אחרת שגיאה', () => {
    expect(parseYear('')).toBeNull()
    expect(parseYear(' 2028 ')).toBe(2028)
    expect(parseYear('28')).toBeUndefined()
    expect(parseYear('שנה')).toBeUndefined()
  })
})

describe('מסך ניהול הכיתות', () => {
  it('הוספת כיתה שולחת שם ושנת סיום', async () => {
    const calls = mount([])
    fireEvent.click(await screen.findByRole('button', { name: T.homeClasses.newClass }))
    fireEvent.change(screen.getByLabelText(new RegExp(T.homeClasses.name)), { target: { value: 'כיתה 3' } })
    fireEvent.change(screen.getByLabelText(new RegExp(`^${T.homeClasses.year}`)), { target: { value: '2029' } })
    fireEvent.click(screen.getByRole('button', { name: T.homeClasses.add }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0].method).toBe('POST')
    expect(calls[0].url).toMatch(/\/home-classes$/)
    expect(calls[0].body).toEqual({ name: 'כיתה 3', graduation_year: 2029 })
    expect(await screen.findByText(T.homeClasses.added)).toBeTruthy()
  })

  it('שנת סיום לא תקינה: הודעה, והשמירה נעולה', async () => {
    mount([])
    fireEvent.click(await screen.findByRole('button', { name: T.homeClasses.newClass }))
    fireEvent.change(screen.getByLabelText(new RegExp(T.homeClasses.name)), { target: { value: 'כיתה 3' } })
    fireEvent.change(screen.getByLabelText(new RegExp(`^${T.homeClasses.year}`)), { target: { value: 'abc' } })
    expect(screen.getByText(T.homeClasses.badYear)).toBeTruthy()
    expect((screen.getByRole('button', { name: T.homeClasses.add }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('עריכה שולחת PUT עם הערכים הקיימים והשינוי', async () => {
    const calls = mount([row()])
    fireEvent.click(await screen.findByRole('button', { name: `${T.homeClasses.edit} כיתה 1` }))
    fireEvent.change(screen.getByLabelText(new RegExp(`^${T.homeClasses.year}`)), { target: { value: '2030' } })
    fireEvent.click(screen.getByRole('button', { name: T.homeClasses.save }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0].method).toBe('PUT')
    expect(calls[0].url).toMatch(/\/home-classes\/4$/)
    expect(calls[0].body).toEqual({ name: 'כיתה 1', graduation_year: 2030 })
  })

  it('שם כפול: ההודעה מהשרת מוצגת', async () => {
    vi.stubGlobal('fetch', vi.fn(async (_u: string, init?: RequestInit) => (init?.method === 'POST'
      ? json({ code: 'bad_request', message_he: 'כבר יש כיתה בשם כיתה 1 עם שנת סיום 2028', details: null }, 400)
      : json([row()]))))
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><ToastProvider><MemoryRouter><HomeClasses /></MemoryRouter></ToastProvider></QueryClientProvider>)
    fireEvent.click(await screen.findByRole('button', { name: T.homeClasses.newClass }))
    fireEvent.change(screen.getByLabelText(new RegExp(T.homeClasses.name)), { target: { value: 'כיתה 1' } })
    fireEvent.change(screen.getByLabelText(new RegExp(`^${T.homeClasses.year}`)), { target: { value: '2028' } })
    fireEvent.click(screen.getByRole('button', { name: T.homeClasses.add }))
    expect(await screen.findByText('כבר יש כיתה בשם כיתה 1 עם שנת סיום 2028')).toBeTruthy()
  })

  it('מחיקה של כיתה ריקה – אחרי אישור', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const calls = mount([row()])
    fireEvent.click(await screen.findByRole('button', { name: `${T.homeClasses.delete} כיתה 1` }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0].method).toBe('DELETE')
    expect(calls[0].url).toMatch(/\/home-classes\/4$/)
  })

  it('כיתה עם תלמידות: הלחיצה מציגה כמה תלמידות משויכות, ולא נשלחת מחיקה', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const reason = 'אי אפשר למחוק את הכיתה כיתה 1: משויכות אליה 3 תלמידות.'
    const calls = mount([row({ student_count: 3, delete_block: reason })])
    fireEvent.click(await screen.findByRole('button', { name: `${T.homeClasses.delete} כיתה 1` }))
    expect(await screen.findByText(reason)).toBeTruthy()
    expect(confirm).not.toHaveBeenCalled()
    expect(calls).toHaveLength(0)
  })
})

describe('הרשאות המסך והתפריט', () => {
  const me = (...roles: string[]) => ({ roles, settings: {} }) as unknown as Me
  it('מזכירה ותפקיד-על נכנסות; מרכזת ותלמידה לא', () => {
    expect(canAccess(me('secretary'), '/home-classes')).toBe(true)
    expect(canAccess(me('super_role'), '/home-classes')).toBe(true)
    expect(canAccess(me('coordinator'), '/home-classes')).toBe(false)
    expect(canAccess(me('student'), '/home-classes')).toBe(false)
  })

  it('הקישור בתפריט: פעם אחת למזכירה עם תפקיד-על, ולא למרכזת', () => {
    const hrefs = (...roles: string[]) => {
      const { container } = render(<MemoryRouter><StaffNav has={(...r) => r.some((x) => roles.includes(x))} /></MemoryRouter>)
      const out = Array.from(container.querySelectorAll('a')).map((a) => a.getAttribute('href'))
      cleanup()
      return out.filter((h) => h === '/home-classes').length
    }
    expect(hrefs('secretary')).toBe(1)
    expect(hrefs('super_role')).toBe(1)
    expect(hrefs('secretary', 'super_role')).toBe(1)
    expect(hrefs('coordinator')).toBe(0)
  })
})
