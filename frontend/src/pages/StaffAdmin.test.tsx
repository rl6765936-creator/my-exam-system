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

describe('ניהול: לשוניות צדיות ומספרים', () => {
  it('כל לשונית מציגה את מספר הפריטים שלה, והמעבר בין לשוניות מחליף את הרשימה', async () => {
    stub((u) => (u.includes('/basedata')
      ? { specializations: [{ id: 1, name: 'חינוך מיוחד', color: '#112233', active: true }], coordinators: [], home_classes: [], subjects: [{ id: 1, name: 'תנ"ך', coordinator_id: null, coordinator: null, active: true }, { id: 2, name: 'הלכה', coordinator_id: 3, coordinator: 'דנה', active: true }] }
      : [USER(1, ['coordinator']), USER(2, ['secretary']), USER(3, ['coordinator'], false)]))
    wrap(<Admin />)
    const users = await screen.findByRole('tab', { name: new RegExp(T.admin.tabUsers) })
    expect(users.textContent).toContain('3')
    expect(screen.getByRole('tab', { name: new RegExp(T.admin.tabSubjects) }).textContent).toContain('2')
    expect(users.getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('משתמשת 1')).toBeTruthy()
    fireEvent.click(screen.getByRole('tab', { name: new RegExp(T.admin.tabSpecs) }))
    expect(users.getAttribute('aria-selected')).toBe('false')
    expect(screen.getByText('חינוך מיוחד')).toBeTruthy()
    expect(screen.queryByText('משתמשת 1')).toBeNull()
  })

  it('רשימה ארוכה מוצגת ב-8 בעמוד, ויש עימוד', async () => {
    stub((u) => (u.includes('/basedata') ? { specializations: [], coordinators: [], home_classes: [], subjects: [] } : Array.from({ length: 11 }, (_, i) => USER(i + 1, ['coordinator']))))
    wrap(<Admin />)
    await screen.findByText('משתמשת 1')
    expect(screen.getAllByRole('button', { name: new RegExp(T.admin.edit) })).toHaveLength(8)
    fireEvent.click(screen.getByRole('button', { name: 'עמוד 2' }))
    expect(screen.getAllByRole('button', { name: new RegExp(T.admin.edit) })).toHaveLength(3)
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
  it('כל קבוצה היא לשונית צדית עם מספר, ובלשונית רק הגדרות הקבוצה', async () => {
    const item = (key: string, group: string) => ({ key, label: `הגדרה ${key}`, group, source: 'אפיון', kind: 'int', value: 5, default: 5, min: 1, max: 9, nullable: false, choices: [], updated_at: null, updated_by: null })
    stub(() => [item('a', 'אישורים'), item('b', 'אישורים'), item('c', 'שבת וחג')])
    wrap(<SystemSettings />)
    const tabs = await screen.findAllByRole('tab')
    expect(tabs.map((t) => t.textContent)).toEqual(['אישורים2', 'שבת וחג1'])
    expect(screen.getByText('הגדרה a')).toBeTruthy()
    expect(screen.queryByText('הגדרה c')).toBeNull()
    fireEvent.click(tabs[1])
    expect(screen.getByText('הגדרה c')).toBeTruthy()
  })
})
