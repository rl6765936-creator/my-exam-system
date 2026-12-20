// @vitest-environment jsdom
// FIX69 (#354): הזזה רגילה ליום של מבחן קודש – הערת ההשלמה, ובקשת אישור גם בלי התנגשות של ממש.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import EventPage from './EventPage'

const auth = vi.hoisted(() => ({ current: {} as { me: any; has: (...r: string[]) => boolean } }))
vi.mock('../auth', () => ({ useAuth: () => auth.current }))

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>
function stubFetch(h: Handler) {
  const f = vi.fn(async (url: string, init?: RequestInit) => h(String(url), init))
  vi.stubGlobal('fetch', f)
  return f
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes><Route path="/events/:id" element={<EventPage />} /><Route path="*" element={<div>אחר</div>} /></Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

const EVENT = {
  id: 7, type: 'internal_exam', type_label: 'מבחן פנימי', title: 'מבחן בדיקה', subject_id: 1, subject: 'לקויות למידה',
  group_type: 'specialization', group_id: 3, group: 'חינוך מיוחד', date: '2099-03-03', time: '09:00', students_count: 1,
  blocked_before: 0, blocked_after: 0, fixed: false, status: 'published', status_label: 'פורסם',
  owner: { id: 5, name: 'מרים', phone: null }, full: true, can_manage: true, moved: false, source: 'manual',
  partial_class: false, prep_start: null, duration_minutes: 60, teacher_name: '', description: '', internal_notes: '',
  postponable: true, max_postpone_days: null, allow_advance: false, max_advance_days: null, typed_by: null,
  needs_attention: null, list_status: 'none', files: [], requests: [], notes: [], participants: [],
}


beforeEach(() => {
  auth.current = { me: { id: 5, full_name: 'מרים', groups: [], subjects: [] }, has: (...r: string[]) => r.includes('coordinator') }
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('לשונית מהקישור', () => {
const KODESH = { event_id: 9, title: 'השקפה', date: '2099-03-10', coordinator: 'פסי', coordinator_id: 8, students: 4, can_return: true }
const PREVIEW = {
  status: 'load', has_clash: false, load_only: true, needs_approval_from: ['פסי'], alternatives: [], findings: [],
  students: 10, adjacent: [], chains: [], chain_ceiling: 3, chain_explanation: null, exceptional_day: null,
  kodesh_makeups: [KODESH], needs_request: true, open_requests: 0, approved_postponements: 0, makeups_on_new_day: 0,
}

describe('שינוי תאריך ליום של מבחן קודש', () => {
  it('מציג מי עוברת להשלמה, ושולח בקשה למרכזת הקודש במקום לשמור מיד', async () => {
    const f = stubFetch((url) => {
      if (url.includes('/change-date/preview')) return json(PREVIEW)
      if (url.includes('/change-date')) return json({ saved: true, status: 'pending', request_id: 1 })
      if (url.includes('/load-map')) return json({ month: '2099-03', students: 0, days: [] })
      if (url.endsWith('/events/7')) return json(EVENT)
      return json([])
    })
    renderAt('/events/7?change=1&date=2099-03-10')
    expect((await screen.findByTestId('kodesh-makeup')).textContent).toContain('יעברו להשלמה של מבחן הקודש')
    expect(screen.queryByText(T.eventPage.saveNewDate)).toBeNull()
    fireEvent.change(document.querySelector('textarea') as HTMLTextAreaElement, { target: { value: 'סיבה' } })
    fireEvent.click(screen.getByText(T.eventPage.sendRequestTo(['פסי'])))
    await waitFor(() => {
      const sent = f.mock.calls.find(([u, i]) => String(u).endsWith('/change-date') && i?.method === 'POST')
      expect(JSON.parse(String(sent?.[1]?.body)).send_request).toBe(true)
    })
  })
})
