// @vitest-environment jsdom
// FIX53 (#316): לחיצה כפולה על החלטה בבקשת אישור או על "הוספת הערה" שולחת בקשה אחת, והכפתור נעול בזמן השליחה.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ActionList } from './pages/CoordinatorHome'
import { ApprovalPage } from './pages/Approvals'
import { SlotPage } from './pages/Slots'
import SuperRequests from './pages/SuperRequests'
import { T } from './texts'
import { ToastProvider } from './ui'

vi.mock('./auth', () => ({ useAuth: () => ({ me: { id: 9 }, has: (...r: string[]) => r.includes('coordinator') }) }))

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })

/** GET מחזיר את `data`; ‏POST נשאר פתוח עד release(). */
function stub(data: unknown) {
  let release: () => void = () => {}
  const f = vi.fn((_url: string, init?: RequestInit) => (init?.method === 'POST'
    ? new Promise<Response>((r) => { release = () => r(json({ ok: true, status: 'approved' })) })
    : Promise.resolve(json(data))))
  vi.stubGlobal('fetch', f)
  return { posts: () => f.mock.calls.filter((c) => c[1]?.method === 'POST'), release: () => release() }
}

function wrap(el: ReactNode, path = '/', at = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><MemoryRouter initialEntries={[at]}>
    <Routes><Route path={path} element={el} /></Routes></MemoryRouter></ToastProvider></QueryClientProvider>)
}

async function doubleClick(name: string, s: ReturnType<typeof stub>) {
  const b = await screen.findByRole('button', { name }) as HTMLButtonElement
  fireEvent.click(b)
  fireEvent.click(b)
  await waitFor(() => expect(s.posts()).toHaveLength(1))
  expect(b.disabled).toBe(true)
  s.release()
}

const REQ = {
  id: 7, kind: 'create', kind_label: 'יצירה', status: 'pending', status_label: 'ממתינה', urgent: false,
  created_at: '2027-01-01T08:00:00', due_at: '2027-01-03T08:00:00', target_date: '2027-02-01',
  event: { id: 3, title: 'מבחן', date: '2027-02-01', time: '09:00', status: 'pending_approval' },
  requester: { id: 1, name: 'חנה' }, approvers: [], clashes: [], can_vote: true, can_cancel: true,
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('לחיצה כפולה (FIX53)', { timeout: 20000 }, () => {
  it.each([T.approvals.approve, T.approvals.cancel])('דף הבקשה: %s', async (name) => {
    const s = stub(REQ)
    wrap(<ApprovalPage />, '/approvals/:id', '/approvals/7')
    await doubleClick(name, s)
    await waitFor(() => expect((screen.getByRole('button', { name }) as HTMLButtonElement).disabled).toBe(false))
  })

  it('מסך הבית של המרכזת: לאשר', async () => {
    const s = stub(null)
    const item = { type: 'approval', id: 7, title: 'מבחן', subtitle: null, urgent: false, due_at: null, link: null, actions: ['approve', 'reject'], data: {} }
    wrap(<ActionList groups={[{ type: 'approval', label: 'אישור', order: 1, count: 1, urgent_count: 0, items: [item] }] as never} sort="urgent" reload={() => {}} />)
    await doubleClick(T.coordinatorHome.approve, s)
    await screen.findByText(T.coordinatorHome.approvedToast)
  })

  it('תפקיד-על: אישור במקום המרכזת', async () => {
    const s = stub([{ type: 'approval', id: 7, title: 'מבחן', subtitle: '', urgent: true, late: false, can_decide: true, coordinators: [], link: null }])
    wrap(<SuperRequests />)
    fireEvent.click(await screen.findByRole('button', { name: new RegExp(T.staffSecretary.super.open) }))
    fireEvent.click(await screen.findByRole('button', { name: T.superRole.approve }))
    fireEvent.change(screen.getByLabelText(T.superRole.reason), { target: { value: 'דחוף' } })
    await doubleClick(T.superRole.confirmApprove, s)
    await screen.findByText(T.superRole.approved)
  })

  it('מועד השלמה: הוספת הערה', async () => {
    const s = stub({ id: 4, date: '2027-02-01', time: '09:00', status: 'open', status_label: 'פתוח', subjects: [], events: [], examinees: [], comments: [], forms: [] })
    wrap(<SlotPage />, '/slots/:id', '/slots/4')
    fireEvent.change(await screen.findByPlaceholderText(T.sessions.commentPlaceholder), { target: { value: 'הערה' } })
    await doubleClick(T.sessions.addComment, s)
  })
})
