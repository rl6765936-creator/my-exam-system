// @vitest-environment jsdom
// STAFF-admin: מסכי הניהול וההגדרות בעיצוב "תיבה נקייה": מדדים, חלוקת מסך, סרגל שמירה דביק ואינדקס קבוצות.
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AuthCtx } from '../auth'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import Admin from './Admin'
import Settings from './Settings'
import SystemSettings from './SystemSettings'

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const stub = (h: (url: string) => unknown) => vi.stubGlobal('fetch', vi.fn(async (url: string) => json(h(String(url)))))
function wrap(el: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><ToastProvider><MemoryRouter>{el}</MemoryRouter></ToastProvider></QueryClientProvider>)
}
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const USER = (id: number, roles: string[], active = true) => ({ id, full_name: `משתמשת ${id}`, username: `u${id}`, phone: '', roles, perms: [], subjects: [], active, secretary_ids: [], coordinator_ids: [] })

describe('ניהול: מדדים וחלוקת מסך', () => {
  it('המדדים סופרים פעילות, מרכזות ומקצועות בלי מרכזת, והחלוקה היא כפתורי לחיצה', async () => {
    stub((u) => (u.includes('/basedata')
      ? { specializations: [], coordinators: [], home_classes: [], subjects: [{ id: 1, name: 'תנ"ך', coordinator_id: null, coordinator: null, active: true }, { id: 2, name: 'הלכה', coordinator_id: 3, coordinator: 'דנה', active: true }] }
      : [USER(1, ['coordinator']), USER(2, ['secretary']), USER(3, ['coordinator'], false)]))
    wrap(<Admin />)
    const tile = async (k: string) => within(await screen.findByTestId(`tile-${k}`)).getByText(/^\d+$/).textContent
    expect(await tile('users')).toBe('2')
    expect(await tile('coordinators')).toBe('1')
    expect(await tile('subjects')).toBe('2')
    expect(await tile('no-coordinator')).toBe('1')
    const users = screen.getByRole('button', { name: T.admin.tabUsers })
    expect(users.getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByRole('button', { name: T.admin.tabSpecs }))
    expect(users.getAttribute('aria-pressed')).toBe('false')
    expect(screen.getByRole('button', { name: T.admin.tabSpecs }).getAttribute('aria-pressed')).toBe('true')
  })
})

describe('הגדרות אישיות: סרגל שמירה', () => {
  it('שינוי בבחירה מדליק "יש שינויים שלא נשמרו", והסרגל מכיל את כפתור השמירה', async () => {
    stub(() => ({ coordinators: [] }))
    const me = { id: 1, full_name: 'שרה', settings: {}, unavailable: null }
    wrap(<AuthCtx.Provider value={{ me, has: (...r: string[]) => r.includes('secretary'), refresh: async () => {} } as never}><Settings /></AuthCtx.Provider>)
    expect(screen.getByRole('status').textContent).toBe(T.staffAdmin.allSaved)
    fireEvent.click(screen.getByRole('button', { name: T.settings.viewMonth }))
    expect(screen.getByRole('status').textContent).toBe(T.staffAdmin.unsaved)
    expect(screen.getByRole('status').parentElement!.querySelector('button')!.textContent).toBe(T.settings.save)
  })
})

describe('הגדרות מערכת: קבוצות', () => {
  it('אינדקס הקבוצות מציג קישור לכל קבוצה, וכל קבוצה היא קטע עם כותרת', async () => {
    const item = (key: string, group: string) => ({ key, label: `הגדרה ${key}`, group, source: 'אפיון', kind: 'int', value: 5, default: 5, min: 1, max: 9, nullable: false, choices: [], updated_at: null, updated_by: null })
    stub(() => [item('a', 'אישורים'), item('b', 'אישורים'), item('c', 'שבת וחג')])
    wrap(<SystemSettings />)
    const nav = await screen.findByRole('navigation', { name: T.staffAdmin.groupsLabel })
    expect(within(nav).getAllByRole('link').map((l) => l.textContent)).toEqual(['אישורים', 'שבת וחג'])
    expect(screen.getByRole('region', { name: 'אישורים' })).toBeTruthy()
    expect(screen.getByText(T.staffAdmin.rowsCount(2))).toBeTruthy()
  })
})
