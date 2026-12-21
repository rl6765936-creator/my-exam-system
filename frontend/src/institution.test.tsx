// @vitest-environment jsdom
// הגדרות מוסד (U16, #457): שם הסמינר בראש המערכת, בהדפסה ובמסך הכניסה, ועריכת הגדרת טקסט במסך הגדרות המערכת.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Shell } from './App'
import { AuthCtx, type Me } from './auth'
import Login from './pages/Login'
import SystemSettings, { type Item } from './pages/SystemSettings'
import { T } from './texts'
import { ToastProvider } from './ui'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

let routes: Record<string, unknown> = {}
let calls: { url: string; init?: RequestInit }[] = []

beforeEach(() => {
  routes = {}
  calls = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url: String(url), init })
    const key = Object.keys(routes).find((k) => String(url).includes(k))
    return json(key ? routes[key] : {})
  }))
  window.scrollTo = vi.fn() as never
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const student = (institution_name: string) => ({
  id: 1, username: 'e', full_name: 'אסתי כהן', roles: ['student'], perms: [], settings: {}, subjects: [], specializations: [], groups: [],
  unavailable: null, substituting: [], student: { home_class: 'כיתה 1' }, postpone_reasons: [], idle_logout_minutes: null,
  secretary_phone: '03-0000000', institution_name,
}) as unknown as Me

function mount(ui: React.ReactNode, me: Me | null, path = '/') {
  const auth = { me, has: (...r: string[]) => !!me && r.some((x) => me.roles.includes(x)), logout: vi.fn(), refresh: vi.fn(), replaceMe: vi.fn(), login: vi.fn() } as never
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AuthCtx.Provider value={auth}><ToastProvider><MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter></ToastProvider></AuthCtx.Provider>
    </QueryClientProvider>,
  )
}

describe('שם הסמינר בראש המערכת ובהדפסה', () => {
  it('מוצג בתפריט, בשורת ההדפסה ובכותרת הדפדפן', async () => {
    mount(<Shell><p>תוכן</p></Shell>, student('סמינר בית יעקב'), '/me')
    expect((await screen.findByTestId('brand-org')).textContent).toBe('סמינר בית יעקב')
    expect(screen.getByTestId('print-org').textContent).toBe('סמינר בית יעקב')
    await waitFor(() => expect(document.title).toContain('סמינר בית יעקב'))
    expect(calls.some((c) => c.url.endsWith('/institution'))).toBe(false) // מחוברת: מ-/me, בלי קריאה נוספת
  })

  it('בלי שם – לא מוצג כלום, והכותרת כמו היום', async () => {
    mount(<Shell><p>תוכן</p></Shell>, student(''), '/me')
    await screen.findByText('תוכן')
    expect(screen.queryByTestId('brand-org')).toBeNull()
    expect(screen.queryByTestId('print-org')).toBeNull()
    await waitFor(() => expect(document.title.endsWith(T.app.brand)).toBe(true))
  })
})

describe('שם הסמינר במסך הכניסה', () => {
  it('נטען מנקודת הקצה הציבורית', async () => {
    routes['/institution'] = { name: 'סמינר בית יעקב' }
    mount(<Login />, null)
    await waitFor(() => expect(screen.getByTestId('login-org').textContent).toBe('סמינר בית יעקב'))
  })

  it('ריק – הכותרת הקבועה', async () => {
    routes['/institution'] = { name: '' }
    mount(<Login />, null)
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/institution'))).toBe(true))
    expect(screen.getByTestId('login-org').textContent).toBe(T.login.eyebrow)
  })
})

const item = (over: Partial<Item> = {}): Item => ({
  key: 'institution.name', label: 'שם הסמינר', group: 'פרטי המוסד', source: 'U16', kind: 'text', value: '', default: '',
  min: null, max: 80, nullable: false, choices: [], updated_at: null, updated_by: null, ...over,
})

describe('מסך הגדרות מערכת: הגדרת טקסט', () => {
  it('שדה טקסט עם אורך מרבי, ושמירה עם הערך המנורמל', async () => {
    routes['/settings/institution.name'] = item({ value: 'סמינר בית יעקב' })
    routes['/settings'] = [item()]
    mount(<SystemSettings />, student(''))
    const field = (await screen.findByLabelText('שם הסמינר')) as HTMLInputElement
    expect(field.maxLength).toBe(80)
    expect(screen.getByText(T.systemSettings.textMax(80))).toBeTruthy()
    const save = screen.getByRole('button', { name: T.systemSettings.save }) as HTMLButtonElement
    expect(save.disabled).toBe(true)
    fireEvent.change(field, { target: { value: '  סמינר   בית יעקב ' } })
    expect(save.disabled).toBe(false)
    fireEvent.click(save)
    await waitFor(() => expect(calls.some((c) => c.init?.method === 'PUT')).toBe(true))
    const put = calls.find((c) => c.init?.method === 'PUT')!
    expect(put.url).toContain('/settings/institution.name')
    expect(JSON.parse(String(put.init!.body))).toEqual({ value: 'סמינר בית יעקב' })
  })

  it('ערך ריק מוצג כ"ריק" בברירת המחדל', async () => {
    routes['/settings'] = [item({ key: 'institution.secretary_phone', label: 'טלפון המזכירות', max: 30 })]
    mount(<SystemSettings />, student(''))
    expect(await screen.findByText(new RegExp(`${T.systemSettings.default} ${T.systemSettings.textEmpty}`))).toBeTruthy()
  })
})
