// @vitest-environment jsdom
// סיסמאות זמניות לכיתות ודף הפתקים להדפסה (U13, #454).
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { canAccess } from '../access'
import type { Me } from '../auth'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import StudentPasswords, { PasswordNotes, type PasswordNote } from './StudentPasswords'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const P = T.studentPasswords
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const NOTES: PasswordNote[] = [
  { student_id: 1, full_name: 'רחל לוי', home_class: 'כיתה 1', login: '123456782', temp_password: 'abcd2345xy' },
  { student_id: 2, full_name: 'שרה כהן', home_class: 'כיתה 1', login: '000000018', temp_password: 'zzkm7788pq' },
]
const CLASSES = [
  { id: 4, name: 'כיתה 1', students: 2, with_active_account: 1, without_active_account: 1 },
  { id: 5, name: 'כיתה 2', students: 3, with_active_account: 0, without_active_account: 3 },
]

function setup() {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    void init // הטיפוס של הקריאה כולל את הגוף, לבדיקה שלו בהמשך
    if (String(url).endsWith('/student-passwords/classes')) return json(CLASSES)
    if (String(url).endsWith('/student-passwords/preview')) return json({ count: 2, replacing: 1, home_classes: ['כיתה 1'] })
    return json({ count: 2, notes: NOTES })
  })
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><StudentPasswords /></ToastProvider></QueryClientProvider>)
  return fetchMock
}

describe('פתקי הסיסמאות', () => {
  it('פתק לכל תלמידה: שם, כיתה, שם משתמשת מלא והסיסמה הזמנית', () => {
    render(<PasswordNotes notes={NOTES} />)
    const notes = screen.getByTestId('pw-notes').querySelectorAll('.pw-note')
    expect(notes).toHaveLength(2)
    expect(notes[0].textContent).toContain('רחל לוי')
    expect(notes[0].textContent).toContain('כיתה 1')
    expect(notes[0].textContent).toContain('123456782')
    expect(notes[0].textContent).toContain('abcd2345xy')
    expect(notes[1].textContent).toContain('zzkm7788pq')
    expect(screen.getAllByText(P.noteFooter)).toHaveLength(2)
  })
})

describe('המסך', () => {
  it('בחירה, אישור עם מספר התלמידות, יצירה והדפסה', async () => {
    const fetchMock = setup()
    fireEvent.click(await screen.findByRole('checkbox', { name: /כיתה 1/ }))
    fireEvent.click(screen.getByRole('button', { name: P.check }))
    expect(await screen.findByText(P.confirm(2, 1))).toBeTruthy()
    expect(P.confirm(2, 1)).toContain('ייווצרו סיסמאות ל-2 תלמידות. סיסמאות קיימות יוחלפו')
    fireEvent.click(screen.getByRole('button', { name: P.create }))
    expect(await screen.findByText(P.created(2))).toBeTruthy()
    const [, init] = fetchMock.mock.calls.find(([u, i]) => String(u).endsWith('/student-passwords') && i?.method === 'POST')!
    expect(JSON.parse(String(init!.body))).toEqual({ home_class_ids: [4], only_without_account: false, expected_count: 2 })
    expect(screen.getByText('abcd2345xy')).toBeTruthy()
    const print = vi.fn()
    window.print = print
    fireEvent.click(screen.getByRole('button', { name: P.print }))
    expect(print).toHaveBeenCalledOnce()
  })

  it('הסיסמאות לא נשמרות בדפדפן, וסיום מוחק אותן מהמסך', async () => {
    setup()
    const setItem = vi.spyOn(Storage.prototype, 'setItem')
    fireEvent.click(await screen.findByRole('checkbox', { name: /כיתה 2/ }))
    fireEvent.click(screen.getByRole('button', { name: P.check }))
    fireEvent.click(await screen.findByRole('button', { name: P.create }))
    await screen.findByText('abcd2345xy')
    expect(setItem.mock.calls.some((c) => String(c[1]).includes('abcd2345xy'))).toBe(false)
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.click(screen.getByRole('button', { name: P.done }))
    await waitFor(() => expect(screen.queryByText('abcd2345xy')).toBeNull())
  })

  it('בלי בחירה אי אפשר לבדוק', async () => {
    setup()
    expect((await screen.findByRole('button', { name: P.check }) as HTMLButtonElement).disabled).toBe(true)
  })
})

describe('הרשאות המסך', () => {
  const me = (r: string) => ({ roles: [r] }) as unknown as Me
  it('רק מזכירות, כמו "איפוס סיסמה"', () => {
    expect(canAccess(me('secretary'), '/secretary/student-passwords')).toBe(true)
    expect(canAccess(me('coordinator'), '/secretary/student-passwords')).toBe(false)
    expect(canAccess(me('super_role'), '/secretary/student-passwords')).toBe(false)
    expect(canAccess(me('student'), '/secretary/student-passwords')).toBe(false)
  })
})
