// @vitest-environment jsdom
// FIX65 (#348, ט890): בקשה של כמה מרכזות – המזכירה רואה בשם אילו מרכזות האישור שלה יירשם.
import { cleanup, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApprovalPage } from './pages/Approvals'
import { T } from './texts'
import { ToastProvider } from './ui'

vi.mock('./auth', () => ({ useAuth: () => ({ me: { id: 5 }, has: (...r: string[]) => r.includes('secretary') }) }))

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })

const REQ = {
  id: 7, kind: 'create', kind_label: 'יצירה', status: 'pending', status_label: 'ממתינה', urgent: false,
  created_at: '2027-01-01T08:00:00', due_at: '2027-01-03T08:00:00', target_date: '2027-02-01',
  event: { id: 3, title: 'מבחן', date: '2027-02-01', time: '09:00', status: 'pending_approval' },
  requester: { id: 1, name: 'חנה' }, approvers: [], clashes: [], can_vote: true, can_cancel: false,
  approve_only: true, secretary_on_behalf: ['מרים'],
}

function show(data: unknown) {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(json(data))))
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><MemoryRouter initialEntries={['/approvals/7']}>
    <Routes><Route path="/approvals/:id" element={<ApprovalPage />} /></Routes></MemoryRouter></ToastProvider></QueryClientProvider>)
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('מזכירה מאשרת בשם מי שהתירה (FIX65)', { timeout: 20000 }, () => {
  it('מוצג בשם אילו מרכזות האישור חל, ואין כפתור דחייה', async () => {
    show(REQ)
    expect(await screen.findByText(T.approvals.onBehalfOf(['מרים']))).toBeTruthy()
    expect(screen.getByRole('button', { name: T.approvals.approveInstead })).toBeTruthy()
    expect(screen.queryByRole('button', { name: T.approvals.reject })).toBeNull()
  })
})
