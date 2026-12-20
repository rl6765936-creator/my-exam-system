// @vitest-environment jsdom
// כניסה ראשונה של מרכזת (R2, #241): חלונית חובה עם "אילו בקשות המזכירות רשאיות לאשר בשמי", פעם אחת בחשבון.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AuthCtx, type Me } from '../auth'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import CoordinatorSetup from './CoordinatorSetup'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const ITEM = {
  key: 'secretary.approve_on_behalf', label: 'אילו בקשות המזכירות רשאיות לאשר בשמי', group: 'המזכירות', help: '', kind: 'multi',
  value: [], default: [], max_length: null, min: null, max: null,
  choices: [{ value: 'conflict', label: 'התנגשות' }, { value: 'postpone', label: 'בקשת דחייה' }],
}

function setup(needed: boolean) {
  const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () => json([ITEM]))
  vi.stubGlobal('fetch', fetchMock)
  const refresh = vi.fn(async () => {})
  const me = { roles: ['coordinator'], settings: {}, coordinator_setup_needed: needed } as unknown as Me
  const ctx = { me, loading: false, firstInYear: false, login: async () => {}, logout: () => {}, refresh, replaceMe: () => {}, has: () => true }
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><AuthCtx.Provider value={ctx}><ToastProvider><CoordinatorSetup /></ToastProvider></AuthCtx.Provider></QueryClientProvider>)
  return { fetchMock, refresh }
}

describe('כניסה ראשונה של מרכזת', () => {
  it('לא מוצגת כשכבר עברה על ההגדרות', () => {
    const { fetchMock } = setup(false)
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('ברירת המחדל: אף סוג לא מסומן, ושמירה שולחת את הבחירה וסוגרת את החלונית', async () => {
    const { fetchMock, refresh } = setup(true)
    expect(await screen.findByRole('dialog', { name: T.coordinatorSetup.title })).toBeTruthy()
    expect((await screen.findByLabelText('בקשת דחייה') as HTMLInputElement).checked).toBe(false)
    fireEvent.click(screen.getByLabelText('בקשת דחייה'))
    fireEvent.click(screen.getByRole('button', { name: T.coordinatorSetup.save }))
    await waitFor(() => expect(refresh).toHaveBeenCalled())
    const [url, init] = fetchMock.mock.calls.find(([, i]) => i?.method === 'POST')!
    expect(String(url)).toContain('/me/coordinator-settings/onboarding')
    expect(JSON.parse(String(init!.body))).toEqual({ values: { 'secretary.approve_on_behalf': ['postpone'] } })
  })
})
