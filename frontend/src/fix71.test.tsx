// @vitest-environment jsdom
// FIX71 (#359): עריכת מקצועות והתמחויות והורדה מהבחירה (החלטה 1431), ו"שינוי תאריך" גם במבחן קבוע (החלטה 1432).
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { T } from './texts'
import { ToastProvider } from './ui'
import Admin from './pages/Admin'
import EventPage from './pages/EventPage'

const auth = vi.hoisted(() => ({ current: {} as { me: any; has: (...r: string[]) => boolean } }))
vi.mock('./auth', () => ({ useAuth: () => auth.current }))

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>
function stubFetch(h: Handler) {
  const f = vi.fn(async (url: string, init?: RequestInit) => h(String(url), init))
  vi.stubGlobal('fetch', f)
  return f
}
function wrap(el: ReactNode, path = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}><ToastProvider><MemoryRouter initialEntries={[path]}>{el}</MemoryRouter></ToastProvider></QueryClientProvider>,
  )
}

const BASE = {
  home_classes: [],
  specializations: [{ id: 1, name: 'חינוך מיוחד', color: '#111111', active: true }, { id: 2, name: 'צילום', color: '#222222', active: false }],
  subjects: [
    { id: 10, name: 'דידקטיקה', specialization_id: 1, coordinator_id: 5, coordinator: 'מרים', is_kodesh: false, active: true },
    { id: 11, name: 'צילום ישן', specialization_id: 2, coordinator_id: null, coordinator: null, is_kodesh: false, active: false },
  ],
  coordinators: [],
}

beforeEach(() => {
  vi.stubGlobal('scrollTo', vi.fn())
  auth.current = { me: { id: 1, full_name: 'רבקה', groups: [], subjects: [] }, has: (...r: string[]) => r.includes('super_role') }
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('מקצועות במסך הניהול', () => {
  it('עריכת מקצוע שולחת שם, התמחות וקודש', async () => {
    const f = stubFetch((url) => (url.includes('/basedata') ? json(BASE) : url.includes('/admin/users') ? json([]) : json({ ok: true })))
    wrap(<Admin />)
    fireEvent.click(await screen.findByRole('tab', { name: new RegExp(T.admin.tabSubjects) }))
    const row = (await screen.findByText('דידקטיקה')).closest('.st-row')!
    fireEvent.click([...row.querySelectorAll('button')].find((b) => b.textContent === T.admin.edit)!)
    const name = await screen.findByDisplayValue('דידקטיקה')
    fireEvent.change(name, { target: { value: 'דידקטיקה מתוקנת' } })
    fireEvent.click(screen.getAllByLabelText(T.admin.kodeshSubject).at(-1)!)
    fireEvent.click(screen.getByRole('button', { name: T.admin.save }))
    await waitFor(() => expect(f.mock.calls.some(([u, i]) => String(u).endsWith('/admin/subjects/10') && i?.method === 'PUT')).toBe(true))
    const [, init] = f.mock.calls.find(([u, i]) => String(u).endsWith('/admin/subjects/10') && i?.method === 'PUT')!
    expect(JSON.parse(String(init!.body))).toEqual({ name: 'דידקטיקה מתוקנת', specialization_id: 1, is_kodesh: true })
  })

  it('הורדה מהבחירה והחזרה, ומקצוע שהורד מסומן', async () => {
    const f = stubFetch((url) => (url.includes('/basedata') ? json(BASE) : url.includes('/admin/users') ? json([]) : json({ ok: true })))
    wrap(<Admin />)
    fireEvent.click(await screen.findByRole('tab', { name: new RegExp(T.admin.tabSubjects) }))
    const old = (await screen.findByText('צילום ישן')).closest('.st-row')!
    expect(old.textContent).toContain(T.admin.retired)
    fireEvent.click(screen.getByRole('button', { name: T.admin.restore }))
    fireEvent.click(screen.getByRole('button', { name: T.admin.retire }))
    await waitFor(() => {
      const bodies = f.mock.calls.filter(([u]) => /\/admin\/subjects\/\d+\/active$/.test(String(u))).map(([u, i]) => [String(u).split('/api')[1], JSON.parse(String(i!.body))])
      expect(bodies).toEqual(expect.arrayContaining([['/admin/subjects/11/active', { active: true }], ['/admin/subjects/10/active', { active: false }]]))
    })
  })

  it('השרת מסרב (מבחנים עתידיים): ההודעה מוצגת', async () => {
    const msg = 'אי אפשר להוריד את המקצוע דידקטיקה מהבחירה: יש 2 מבחנים עתידיים. אפשר להוריד אחרי שיסתיימו.'
    stubFetch((url) => (url.includes('/basedata') ? json(BASE) : url.includes('/admin/users') ? json([])
      : json({ code: 'bad_request', message_he: msg, details: null }, 400)))
    wrap(<Admin />)
    fireEvent.click(await screen.findByRole('tab', { name: new RegExp(T.admin.tabSubjects) }))
    fireEvent.click(await screen.findByRole('button', { name: T.admin.retire }))
    expect(await screen.findByText(msg)).toBeTruthy()
  })

  it('התמחות: עריכה, וברשימת המקצוע החדש רק התמחויות פעילות', async () => {
    const f = stubFetch((url) => (url.includes('/basedata') ? json(BASE) : url.includes('/admin/users') ? json([]) : json({ ok: true })))
    wrap(<Admin />)
    fireEvent.click(await screen.findByRole('tab', { name: new RegExp(T.admin.tabSubjects) }))
    await screen.findByText('דידקטיקה')
    const newSpecSelect = screen.getAllByRole('combobox').at(-1) as HTMLSelectElement
    expect([...newSpecSelect.options].map((o) => o.text)).toEqual([T.admin.noSpec, 'חינוך מיוחד'])
    fireEvent.click(screen.getByRole('tab', { name: new RegExp(T.admin.tabSpecs) }))
    const card = (await screen.findByText('חינוך מיוחד')).closest('.st-row')!
    fireEvent.click([...card.querySelectorAll('button')].find((b) => b.textContent === T.admin.edit)!)
    fireEvent.change(await screen.findByDisplayValue('חינוך מיוחד'), { target: { value: 'חינוך מיוחד א' } })
    fireEvent.click(screen.getByRole('button', { name: T.admin.save }))
    await waitFor(() => expect(f.mock.calls.some(([u, i]) => String(u).endsWith('/admin/specializations/1') && i?.method === 'PUT'
      && JSON.parse(String(i.body)).name === 'חינוך מיוחד א')).toBe(true))
  })
})

describe('מבחן קבוע', () => {
  it('"שינוי תאריך" מוצג גם במבחן קבוע (כמו בשרת)', async () => {
    auth.current = { me: { id: 5, full_name: 'מרים', groups: [], subjects: [] }, has: (...r: string[]) => r.includes('coordinator') }
    const EVENT = {
      id: 7, type: 'internal_exam', type_label: 'מבחן פנימי', title: 'מבחן קבוע', subject_id: 1, subject: 'לקויות למידה',
      group_type: 'specialization', group_id: 3, group: 'חינוך מיוחד', date: '2099-03-03', time: '09:00', students_count: 1,
      blocked_before: 0, blocked_after: 0, fixed: true, status: 'published', status_label: 'פורסם',
      owner: { id: 5, name: 'מרים', phone: null }, full: true, can_manage: true, moved: false, source: 'manual',
      partial_class: false, prep_start: null, duration_minutes: 60, teacher_name: '', description: '', internal_notes: '',
      postponable: true, max_postpone_days: null, allow_advance: false, max_advance_days: null, typed_by: null,
      needs_attention: null, list_status: 'none', files: [], requests: [], notes: [], participants: [],
    }
    stubFetch((url) => (url.includes('/makeup-form') ? json(null) : json(EVENT)))
    wrap(<Routes><Route path="/events/:id" element={<EventPage />} /></Routes>, '/events/7')
    expect(await screen.findByRole('button', { name: T.eventPage.changeDate })).toBeTruthy()
  })
})
