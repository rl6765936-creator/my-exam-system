// @vitest-environment jsdom
// הודעה לכל הכיתה (U10, #449): הטופס (ספירת נמענות, ערוצים, אורך הצינתוק), "ההודעות ששלחתי" ו"מי ראתה".
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import axe from 'axe-core'
import { canAccess } from '../access'
import type { Me } from '../auth'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { ComposeForm, formError, MessageCard, MessageDetailView, type MessageDetail, type Options } from './ClassMessages'

const M = T.classMessages
const json = (b: unknown) => new Response(JSON.stringify(b), { status: 200, headers: { 'content-type': 'application/json' } })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

function wrap(el: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><ToastProvider><MemoryRouter>{el}</MemoryRouter></ToastProvider></QueryClientProvider>)
}

const OPTIONS: Options = {
  call_max_chars: 20,
  groups: [
    { group_type: 'home_class', group_id: 1, name: 'כיתה א', count: 30 },
    { group_type: 'specialization', group_id: 3, name: 'חינוך מיוחד', count: 20 },
  ],
}

const summary = { id: 4, title: 'שינוי בחדר', body: 'חדר 12', created_at: '2026-12-21T10:00:00', sender: 'מרים',
  targets: [{ group_type: 'specialization', group_id: 3, name: 'חינוך מיוחד' }], picked_count: 0, total: 3, seen: 1,
  email: false, email_sent: 0, call: true, call_text: 'חדר 12', calls_planned: 2, calls_sent: 1, calls_failed: 0 }

describe('בדיקת הטופס', () => {
  it('כותרת חובה, וטקסט צינתוק חובה ועד המגבלה', () => {
    expect(formError({ title: ' ', call: false, callText: '' }, 20)).toBe(M.errTitle)
    expect(formError({ title: 'א', call: true, callText: '' }, 20)).toBe(M.errCall)
    expect(formError({ title: 'א', call: true, callText: 'א'.repeat(21) }, 20)).toBe(M.errCallLong(20))
    expect(formError({ title: 'א', call: true, callText: 'קצר' }, 20)).toBeNull()
  })
})

describe('טופס השליחה', () => {
  it('מציג "ההודעה תישלח ל-N תלמידות" לפי השרת, ושולח עם הקבוצות והערוצים', async () => {
    const calls: { url: string; body: any }[] = []
    vi.stubGlobal('fetch', vi.fn(async (u: string, init?: RequestInit) => {
      const body = init?.body ? JSON.parse(String(init.body)) : null
      calls.push({ url: String(u), body })
      if (String(u).endsWith('/preview')) return json({ count: 47, with_phone: 45 })
      return json({ ...summary, total: 47 })
    }))
    const onSent = vi.fn()
    wrap(<ComposeForm options={OPTIONS} onSent={onSent} />)
    expect(screen.getByText(M.pickFirst)).toBeTruthy()
    expect((screen.getByRole('button', { name: M.send }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByLabelText(M.groupOption('כיתה א', 30)))
    fireEvent.click(screen.getByLabelText(M.groupOption('חינוך מיוחד', 20)))
    expect(await screen.findByText(M.willSend(47))).toBeTruthy()
    fireEvent.change(screen.getByLabelText(new RegExp(M.msgTitle)), { target: { value: 'שינוי בחדר' } })
    fireEvent.click(screen.getByLabelText(M.call))
    expect(screen.getByText(M.noPhone(2))).toBeTruthy()
    fireEvent.change(screen.getByLabelText(new RegExp(M.callText)), { target: { value: 'חדר 12' } })
    fireEvent.click(screen.getByRole('button', { name: M.send }))
    await waitFor(() => expect(onSent).toHaveBeenCalled())
    const sent = calls.find((c) => c.url.endsWith('/class-messages'))!
    expect(sent.body).toMatchObject({ title: 'שינוי בחדר', call: true, call_text: 'חדר 12', email: false, student_ids: [] })
    expect(sent.body.targets).toEqual([{ group_type: 'home_class', group_id: 1 }, { group_type: 'specialization', group_id: 3 }])
  })

  it('לא שולח כשטקסט הצינתוק חסר, ומציג שגיאה', async () => {
    const f = vi.fn(async (u: string) => json(String(u).endsWith('/preview') ? { count: 3, with_phone: 3 } : summary))
    vi.stubGlobal('fetch', f)
    wrap(<ComposeForm options={OPTIONS} studentIds={[1, 2, 3]} />)
    expect(screen.getByText(M.picked(3))).toBeTruthy()
    await screen.findByText(M.willSend(3))
    fireEvent.change(screen.getByLabelText(new RegExp(M.msgTitle)), { target: { value: 'א' } })
    fireEvent.click(screen.getByLabelText(M.call))
    fireEvent.click(screen.getByRole('button', { name: M.send }))
    expect(await screen.findByText(M.errCall)).toBeTruthy()
    expect(f.mock.calls.some(([u]) => String(u).endsWith('/class-messages'))).toBe(false)
  })

  it('כל השדות עם תווית', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ count: 1, with_phone: 1 })))
    wrap(<ComposeForm options={OPTIONS} />)
    fireEvent.click(screen.getByLabelText(M.call))
    const r = await axe.run(document.body, { runOnly: { type: 'rule', values: ['label'] } })
    expect(r.violations).toEqual([])
  })
})

describe('מסך המעקב', () => {
  it('כרטיס בהודעות ששלחתי: כמה ראו ומצב הצינתוקים', () => {
    wrap(<MessageCard m={summary} />)
    expect(screen.getByText(M.seenOf(1, 3))).toBeTruthy()
    expect(screen.getByText(new RegExp(M.calls(1, 2, 0)))).toBeTruthy()
    expect(screen.getByRole('link', { name: M.open }).getAttribute('href')).toBe('/messages/4')
  })

  it('"מי ראתה": שתי טבלאות – עוד לא ראו, וראו', () => {
    const d: MessageDetail = { ...summary, recipients: [
      { student_id: 1, name: 'שרה כהן', home_class: 'כיתה א', seen: false, email_status: null, call_status: 'planned' },
      { student_id: 2, name: 'רחל לוי', home_class: null, seen: false, email_status: null, call_status: 'no_phone' },
      { student_id: 3, name: 'לאה גל', home_class: null, seen: true, email_status: null, call_status: 'sent' },
    ] }
    wrap(<MessageDetailView d={d} />)
    const notSeen = screen.getByRole('table', { name: M.notSeen })
    expect(notSeen.textContent).toContain('שרה כהן')
    expect(notSeen.textContent).toContain(M.callStatus.no_phone)
    expect(notSeen.textContent).not.toContain('לאה גל')
    expect(screen.getByRole('table', { name: M.seenList }).textContent).toContain('לאה גל')
  })

  it('כולן ראו – הודעה במקום טבלה ריקה', () => {
    wrap(<MessageDetailView d={{ ...summary, recipients: [{ student_id: 3, name: 'לאה', home_class: null, seen: true, email_status: null, call_status: null }] }} />)
    expect(screen.getByText(M.allSeen)).toBeTruthy()
  })
})

describe('הרשאות המסך', () => {
  const me = (r: string) => ({ roles: [r] }) as unknown as Me
  it('כל הצוות נכנסת, תלמידה לא', () => {
    for (const r of ['coordinator', 'secretary', 'super_role']) {
      expect(canAccess(me(r), '/messages')).toBe(true)
      expect(canAccess(me(r), '/messages/4')).toBe(true)
    }
    expect(canAccess(me('student'), '/messages')).toBe(false)
  })
})
