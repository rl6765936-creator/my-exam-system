// @vitest-environment jsdom
// STAFF-secretary: רשימת בקשות האישור כתיבה (רשימה בצד, פירוט בצד השני).
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { ApprovalsList } from './Approvals'

vi.mock('../auth', () => ({ useAuth: () => ({ me: { id: 5 }, has: (...r: string[]) => r.includes('secretary') }) }))

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const req = (id: number, title: string, status = 'pending') => ({
  id, kind: 'move', kind_label: 'הזזה', status, status_label: status === 'pending' ? 'ממתינה' : 'אושרה', urgent: false,
  created_at: '2027-01-01T08:00:00', due_at: '2027-01-03T08:00:00', target_date: '2027-02-01',
  event: { id: 3, title, date: '2027-02-01', time: '09:00', status: 'pending_approval' },
  requester: { id: 1, name: 'חנה' }, approvers: [], clashes: [], can_vote: false, can_cancel: false,
})

function show(routes: Record<string, unknown>) {
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    const key = Object.keys(routes).find((k) => String(url).endsWith(k))
    return Promise.resolve(json(key ? routes[key] : []))
  }))
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider><MemoryRouter><ApprovalsList /></MemoryRouter></ToastProvider></QueryClientProvider>)
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('בקשות אישור: תיבה', { timeout: 20000 }, () => {
  it('הבקשה הראשונה נבחרת ומוצג הפירוט שלה, ואפשר לעבור לבקשה אחרת', async () => {
    show({ '/approvals/pending': [req(1, 'מבחן א'), req(2, 'מבחן ב')], '/approvals/mine': [], '/approvals/1': req(1, 'מבחן א'), '/approvals/2': req(2, 'מבחן ב') })
    const first = await screen.findByTestId('ap-item-1')
    expect(first.getAttribute('aria-current')).toBe('true')
    expect(await screen.findByRole('heading', { level: 2, name: /מבחן א/ })).toBeTruthy()
    fireEvent.click(screen.getByTestId('ap-item-2'))
    expect(await screen.findByRole('heading', { level: 2, name: /מבחן ב/ })).toBeTruthy()
  })

  it('מעבר ל"ששלחתי" מציג את הבקשות ששלחה, ובלי בקשות – הודעת ריק', async () => {
    show({ '/approvals/pending': [], '/approvals/mine': [req(9, 'מבחן ג', 'approved')], '/approvals/9': req(9, 'מבחן ג', 'approved') })
    await screen.findByText(T.approvals.noneOverdue)
    fireEvent.click(screen.getByRole('button', { name: new RegExp(T.approvals.sent) }))
    expect(await screen.findByTestId('ap-item-9')).toBeTruthy()
  })
})
