// @vitest-environment jsdom
// שגיאה מהשרת מוצגת בעברית מתוך message_he (#110).
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError, post } from './api'
import { useApi } from './hooks'
import { T } from './texts'
import { Loading, ToastProvider, useAct } from './ui'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const jsonResponse = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

const FORBIDDEN = { code: 'forbidden', message_he: 'אין הרשאה לפעולה הזו', details: null }

describe('שגיאות מהשרת', () => {
  it('ApiError נושא את message_he, הקוד והפרטים', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(409, { code: 'clash', message_he: 'יש התנגשות', details: { id: 3 } })))
    const err = await api('/events').catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err.message).toBe('יש התנגשות')
    expect(err.code).toBe('clash')
    expect(err.status).toBe(409)
    expect(err.details).toEqual({ id: 3 })
  })

  it('תשובה בלי גוף מתאים מקבלת הודעה כללית בעברית', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('Internal Server Error', { status: 500 })))
    const err = await api('/x').catch((e) => e)
    expect(err.message).toBe(T.errors.server)
  })

  it('כשאין חיבור לשרת מוצגת הודעה בעברית ולא הודעת הדפדפן', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    const err = await api('/x').catch((e) => e)
    expect(err.code).toBe('network')
    expect(err.message).toBe(T.errors.network)
  })

  it('פעולה שנכשלה מציגה הודעה קופצת עם message_he', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(403, FORBIDDEN)))
    function Btn() {
      const act = useAct()
      return <button onClick={() => act(() => post('/events', {}))}>שמירה</button>
    }
    render(<ToastProvider><Btn /></ToastProvider>)
    fireEvent.click(screen.getByText('שמירה'))
    expect(await screen.findByText('אין הרשאה לפעולה הזו')).toBeTruthy()
  })

  it('מסך שהטעינה שלו נכשלה מציג את message_he', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(404, { code: 'not_found', message_he: 'האירוע לא נמצא', details: null })))
    function Page() {
      const { data, error } = useApi<{ title: string }>('/events/1')
      return data ? <div>{data.title}</div> : <Loading error={error} />
    }
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><Page /></QueryClientProvider>)
    expect(await screen.findByText('האירוע לא נמצא')).toBeTruthy()
  })

  it('useApi מחזיר את הנתונים מהשרת ושומר אותם במטמון', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, { title: 'מבחן באנגלית' }))
    vi.stubGlobal('fetch', fetchMock)
    function Page() {
      const { data } = useApi<{ title: string }>('/events/1')
      return <div>{data?.title ?? '…'}</div>
    }
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
    render(<QueryClientProvider client={qc}><Page /><Page /></QueryClientProvider>)
    expect((await screen.findAllByText('מבחן באנגלית')).length).toBe(2)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})
