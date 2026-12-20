// @vitest-environment jsdom
// שבת וחג (החלטה 900): תשובה 503 עם הקוד rest_day מציגה מסך "המערכת סגורה".
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from './api'
import { setRestDay, useRestDay } from './restDay'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  setRestDay(null)
})

const MSG = 'המערכת סגורה בשבת ובחג. היא תחזור לפעול ב-10.05.2031 בשעה 21:00'

function Probe() {
  const rest = useRestDay()
  return <div>{rest ?? 'פתוח'}</div>
}

describe('שבת וחג', () => {
  it('תשובת rest_day מעבירה את כל האתר למסך סגור', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(
      JSON.stringify({ code: 'rest_day', message_he: MSG, details: { reopens_at: '2031-05-10T21:00:00' } }),
      { status: 503, headers: { 'content-type': 'application/json' } })))
    render(<Probe />)
    expect(screen.getByText('פתוח')).toBeTruthy()
    await act(async () => {
      await api('/me').catch(() => null)
    })
    expect(screen.getByText(MSG)).toBeTruthy()
  })

  it('שגיאה אחרת לא סוגרת את האתר', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(
      JSON.stringify({ code: 'server_error', message_he: 'שגיאה', details: null }),
      { status: 503, headers: { 'content-type': 'application/json' } })))
    render(<Probe />)
    await act(async () => {
      await api('/me').catch(() => null)
    })
    expect(screen.getByText('פתוח')).toBeTruthy()
  })
})
