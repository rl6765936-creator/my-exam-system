// @vitest-environment jsdom
// FIX30 (#281): מסך האירוע – לשונית לא מוכרת בקישור, ו"לאשר ולפרסם" אחרי שגיאה ובלחיצה כפולה.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ReasonBox, ToastProvider } from '../ui'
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
const DRAFT = { ...EVENT, status: 'draft', status_label: 'מועד לא סופי' }
const LOAD = {
  status: 'load', has_clash: false, load_only: true, saved: false, needs_approval_from: [], alternatives: [],
  findings: [{ kind: 'load', subkind: '', subkind_label: '', event_id: null, title: '', date: '2099-03-03', group: '', count: 3, my_student_names: [], approver_name: null }],
}

beforeEach(() => {
  auth.current = { me: { id: 5, full_name: 'מרים', groups: [], subjects: [] }, has: (...r: string[]) => r.includes('coordinator') }
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('לשונית מהקישור', () => {
  it('?tab=files (הקישור "חסר טופס השלמה" ממסך הבית) פותח את טופס ההשלמה', async () => {
    stubFetch((url) => (url.includes('/makeup-form') ? json(null) : json(EVENT)))
    renderAt('/events/7?tab=files')
    await screen.findByText('מבחן בדיקה')
    expect(screen.queryByText('טופס מבחן להשלמה')).not.toBeNull()
  })

  it('לשונית שלא קיימת פותחת את הפרטים ולא מסך ריק', async () => {
    stubFetch((url) => (url.includes('/makeup-form') ? json(null) : json(EVENT)))
    renderAt('/events/7?tab=makeup')
    await screen.findByText('מבחן בדיקה')
    expect(screen.getByRole('button', { name: 'פרטים' }).getAttribute('aria-pressed')).toBe('true')
  })

  it('לשונית שאין למשתמשת הזו (אירוע בלי פרטים מלאים) פותחת את הפרטים', async () => {
    stubFetch(() => json({ ...EVENT, full: false, can_manage: false }))
    renderAt('/events/7?tab=history')
    await screen.findByText('מבחן בדיקה')
    expect(screen.getByRole('button', { name: 'פרטים' }).getAttribute('aria-pressed')).toBe('true')
  })
})

describe('לאשר ולפרסם', () => {
  it('אחרי שגיאה מהשרת החלונית מציגה את השגיאה ולא נשארת על "בודקת מול הלוח…"', async () => {
    stubFetch((url, init) => (init?.method === 'POST' && url.endsWith('/publish')
      ? json({ code: 'error', message_he: 'היום הזה הפך לחג', details: null }, 400)
      : json(DRAFT)))
    renderAt('/events/7?publish=1')
    await waitFor(() => expect(screen.getByRole('dialog').textContent).toContain('היום הזה הפך לחג'))
    expect(screen.queryByText('בודקת מול הלוח…')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'סגירה' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('לחיצה כפולה על "לפרסם בכל זאת" שולחת בקשה אחת', async () => {
    let release: () => void = () => {}
    let calls = 0
    const f = stubFetch((url, init) => {
      if (init?.method === 'POST' && url.endsWith('/publish')) {
        calls += 1
        if (calls === 1) return json(LOAD)
        return new Promise((r) => { release = () => r(json({ saved: true, status: 'published' })) })
      }
      return json(DRAFT)
    })
    renderAt('/events/7?publish=1')
    const btn = await screen.findByRole('button', { name: T.clash.publishAnyway })
    fireEvent.click(btn)
    fireEvent.click(btn)
    const publishes = () => f.mock.calls.filter((c) => c[1]?.method === 'POST' && String(c[0]).endsWith('/publish'))
    await waitFor(() => expect(publishes()).toHaveLength(2))
    expect((btn as HTMLButtonElement).disabled).toBe(true)
    release()
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(publishes()).toHaveLength(2)
  })
})

describe('ReasonBox', () => {
  it('לחיצה כפולה בזמן שהשליחה רצה שולחת פעם אחת, ואחרי שגיאה אפשר לשלוח שוב', async () => {
    let release: () => void = () => {}
    const onSend = vi.fn(() => new Promise<void>((r) => { release = r }))
    render(<ReasonBox onSend={onSend} onCancel={() => {}} sendText="שליחה" />)
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'סיבה' } })
    const send = screen.getByRole('button', { name: 'שליחה' }) as HTMLButtonElement
    fireEvent.click(send)
    fireEvent.click(send)
    expect(onSend).toHaveBeenCalledTimes(1)
    expect(send.disabled).toBe(true)
    release()
    await waitFor(() => expect(send.disabled).toBe(false))
    fireEvent.click(send)
    expect(onSend).toHaveBeenCalledTimes(2)
  })
})

describe('צרי עוד אחד כזה', () => {
  it('מרכזת האירוע רואה את הכפתור, והוא פותח טופס אירוע חדש מתוך האירוע הזה', async () => {
    stubFetch((url) => (url.includes('/makeup-form') ? json(null) : json(EVENT)))
    renderAt('/events/7')
    const link = await screen.findByRole('link', { name: T.eventPage.duplicate })
    expect(link.getAttribute('href')).toBe('/events/new?copy=7')
  })

  it('מי שלא מנהלת את האירוע לא רואה את הכפתור', async () => {
    stubFetch(() => json({ ...EVENT, full: false, can_manage: false }))
    renderAt('/events/7')
    await screen.findByText('מבחן בדיקה')
    expect(screen.queryByRole('link', { name: T.eventPage.duplicate })).toBeNull()
  })
})
