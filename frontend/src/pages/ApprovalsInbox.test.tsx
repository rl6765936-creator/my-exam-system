// @vitest-environment jsdom
// STAFF-secretary: רשימת בקשות האישור כתיבה (שורות במלבן עם לשוניות, פתיחה לדף הבקשה).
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
  it('כל בקשה היא שורה עם כפתור פתיחה שמוביל לדף הבקשה', async () => {
    show({ '/approvals/pending': [req(1, 'מבחן א'), req(2, 'מבחן ב')], '/approvals/mine': [] })
    const first = await screen.findByTestId('ap-item-1')
    expect(first.textContent).toContain('מבחן א')
    expect(screen.getAllByText('פתיחה').length).toBe(2)
    expect(screen.getAllByRole('tab').length).toBe(2)
  })

  it('לא מציג יותר מ-8 בקשות בעמוד', async () => {
    show({ '/approvals/pending': Array.from({ length: 10 }, (_, k) => req(k + 1, `מבחן ${k + 1}`)), '/approvals/mine': [] })
    await screen.findByTestId('ap-item-1')
    expect(screen.getAllByText('פתיחה').length).toBe(8)
    fireEvent.click(screen.getByRole('button', { name: 'עמוד 2' }))
    expect(screen.getAllByText('פתיחה').length).toBe(2)
  })

  it('מעבר ל"ששלחתי" מציג את הבקשות ששלחה, ובלי בקשות – הודעת ריק', async () => {
    show({ '/approvals/pending': [], '/approvals/mine': [req(9, 'מבחן ג', 'approved')], '/approvals/9': req(9, 'מבחן ג', 'approved') })
    await screen.findByText(T.approvals.noneOverdue)
    fireEvent.click(screen.getByRole('tab', { name: new RegExp(T.approvals.sent) }))
    expect(await screen.findByTestId('ap-item-9')).toBeTruthy()
  })
})
