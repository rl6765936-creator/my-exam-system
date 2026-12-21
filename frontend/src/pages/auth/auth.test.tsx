// @vitest-environment jsdom
// אבטחת התחברות (משימה 107): הודעת נעילה, סיסמה ראשונה, שכחתי סיסמה ואיפוס בקישור.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from '../../App'
import { AuthCtx, AuthProvider, type Me } from '../../auth'
import { T } from '../../texts'
import { ToastProvider } from '../../ui'
import ChangePassword from './ChangePassword'
import ForgotPassword from './ForgotPassword'
import ResetPassword, { tokenFromHash } from './ResetPassword'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  localStorage.clear()
})

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

const input = (label: string) => screen.getByLabelText(label) as HTMLInputElement
const type = (label: string, value: string) => fireEvent.change(input(label), { target: { value } })

function withProviders(ui: React.ReactNode, path = '/') {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

describe('כניסה: נעילה אחרי ניסיונות כושלים', () => {
  it('מציגה את הודעת הנעילה מהשרת עם כותרת "החשבון נעול זמנית"', async () => {
    const msg = 'בגלל כמה ניסיונות כניסה כושלים, הכניסה נחסמה ל-15 דקות. אפשר לנסות שוב אחר כך, או לפנות למזכירות'
    vi.stubGlobal('fetch', vi.fn(async () => json(423, { code: 'account_locked', message_he: msg, details: { minutes: 15 } })))  // תשובה חדשה לכל קריאה: גם /institution (U16) קוראת לשרת
    withProviders(<AuthProvider><App /></AuthProvider>)
    fireEvent.change(screen.getByLabelText('תעודת זהות או מייל', { exact: false }), { target: { value: '123456782' } })
    type('סיסמה', 'whatever')
    fireEvent.click(screen.getByRole('button', { name: 'כניסה' }))
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain(T.auth.locked)
    expect(alert.textContent).toContain('15 דקות')
  })

  it('יש קישור ל"שכחתי סיסמה" במסך הכניסה', () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(200, {})))
    withProviders(<AuthProvider><App /></AuthProvider>)
    expect(screen.getByRole('link', { name: T.auth.forgot }).getAttribute('href')).toBe('/forgot-password')
  })
})

const ME = { id: 1, full_name: 'משתמשת', roles: ['secretary'], settings: {}, must_change_password: true } as unknown as Me

function renderChange(replaceMe = vi.fn()) {
  const ctx = { me: ME, loading: false, firstInYear: false, login: async () => {}, logout: () => {}, refresh: async () => {}, replaceMe, has: () => false }
  withProviders(<AuthCtx.Provider value={ctx}><ChangePassword /></AuthCtx.Provider>)
  return replaceMe
}

describe('סיסמה ראשונה: חובה להחליף', () => {
  it('משתמשת עם סיסמה זמנית רואה רק את מסך ההחלפה', async () => {
    localStorage.setItem('exam_token', 't')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(200, { ...ME, subjects: [], specializations: [], groups: [], substituting: [] })))
    withProviders(<AuthProvider><App /></AuthProvider>, '/board')
    expect(await screen.findByRole('heading', { name: T.auth.changeTitle })).toBeTruthy()
    expect(screen.queryByText(T.nav.board)).toBeNull()
  })

  it('שתי סיסמאות חדשות שונות – הודעה, בלי פנייה לשרת', () => {
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    renderChange()
    type(T.auth.currentPassword, 'Temp-1234')
    type(T.auth.newPassword, 'New-pass-1')
    type(T.auth.repeatPassword, 'New-pass-2')
    fireEvent.click(screen.getByRole('button', { name: T.auth.save }))
    expect(screen.getByRole('alert').textContent).toContain(T.auth.mismatch)
    expect(fetch).not.toHaveBeenCalled()
  })

  it('אחרי החלפה מוצלחת "מי אני" מתעדכן (ומסך ההחלפה נסגר)', async () => {
    const after = { ...ME, must_change_password: false }
    const fetch = vi.fn().mockResolvedValue(json(200, { ok: true, user: after }))
    vi.stubGlobal('fetch', fetch)
    const replaceMe = renderChange()
    type(T.auth.currentPassword, 'Temp-1234')
    type(T.auth.newPassword, 'New-pass-107')
    type(T.auth.repeatPassword, 'New-pass-107')
    fireEvent.click(screen.getByRole('button', { name: T.auth.save }))
    await waitFor(() => expect(replaceMe).toHaveBeenCalledWith(after))
    const [url, init] = fetch.mock.calls[0]
    expect(url).toMatch(/\/api\/auth\/change-password$/)
    expect(JSON.parse(init.body)).toEqual({ current_password: 'Temp-1234', new_password: 'New-pass-107' })
  })

  it('שגיאה מהשרת (למשל סיסמה קצרה) מוצגת בעברית', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(400, { code: 'bad_request', message_he: 'הסיסמה צריכה להיות באורך 8 תווים לפחות' })))
    renderChange()
    type(T.auth.currentPassword, 'Temp-1234')
    type(T.auth.newPassword, 'short')
    type(T.auth.repeatPassword, 'short')
    fireEvent.click(screen.getByRole('button', { name: T.auth.save }))
    expect((await screen.findByRole('alert')).textContent).toContain('8 תווים לפחות')
  })
})

describe('שכחתי סיסמה (צוות)', () => {
  it('שולחת את המייל ומציגה את התשובה הכללית מהשרת', async () => {
    const generic = 'אם הכתובת רשומה במערכת, נשלח אליה קישור לאיפוס הסיסמה'
    const fetch = vi.fn().mockResolvedValue(json(200, { ok: true, message: generic }))
    vi.stubGlobal('fetch', fetch)
    withProviders(<ForgotPassword />)
    expect(screen.getByText(T.auth.studentForgot)).toBeTruthy() // תלמידה – דרך המזכירות
    type(T.auth.email, 'dvora@example.org')
    fireEvent.click(screen.getByRole('button', { name: T.auth.sendLink }))
    expect((await screen.findByRole('status')).textContent).toBe(generic)
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ email: 'dvora@example.org' })
  })
})

describe('איפוס בקישור מהמייל', () => {
  it('הקישור נקרא מהחלק שאחרי #', () => {
    expect(tokenFromHash('#token=abc-_123')).toBe('abc-_123')
    expect(tokenFromHash('')).toBe('')
  })

  it('שולחת את הקישור והסיסמה החדשה', async () => {
    const fetch = vi.fn().mockResolvedValue(json(200, { ok: true }))
    vi.stubGlobal('fetch', fetch)
    withProviders(<Routes><Route path="/reset-password" element={<ResetPassword />} /></Routes>, '/reset-password#token=tok123')
    type(T.auth.newPassword, 'Reset-pass-107')
    type(T.auth.repeatPassword, 'Reset-pass-107')
    fireEvent.click(screen.getByRole('button', { name: T.auth.save }))
    expect((await screen.findByRole('status')).textContent).toBe(T.auth.resetDone)
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ token: 'tok123', new_password: 'Reset-pass-107' })
  })

  it('בלי קישור – הודעה ואין טופס', () => {
    withProviders(<Routes><Route path="/reset-password" element={<ResetPassword />} /></Routes>, '/reset-password')
    expect(screen.getByRole('alert').textContent).toBe(T.auth.resetNoToken)
    expect(screen.queryByLabelText(T.auth.newPassword)).toBeNull()
  })
})
