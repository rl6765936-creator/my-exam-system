// @vitest-environment jsdom
// הדפסה ליום ההשלמה (U8, #447): בחירת החלקים (כברירת מחדל הכול), הפקה ברקע והורדה.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { DayPrintButton, orderedParts } from './DayPrint'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const D = T.dayPrint
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
const wrap = (el: JSX.Element) => render(<ToastProvider>{el}</ToastProvider>)
const box = (label: string) => screen.getByText(label).closest('label')!.querySelector('input') as HTMLInputElement

describe('הדפסה ליום ההשלמה', () => {
  it('החלקים נשלחים בסדר הקבוע של הקובץ', () => {
    expect(orderedParts(new Set(['labels', 'attendance']))).toEqual(['attendance', 'labels'])
  })

  it('כברירת מחדל הכול מסומן, ובלי אף חלק אי אפשר להפיק', () => {
    wrap(<DayPrintButton sessionId={4} />)
    fireEvent.click(screen.getByText(D.button))
    for (const p of ['attendance', 'signs', 'labels'] as const) expect(box(D.parts[p]).checked).toBe(true)
    for (const p of ['attendance', 'signs', 'labels'] as const) fireEvent.click(box(D.parts[p]))
    expect(screen.getByText(D.pickOne)).toBeTruthy()
    expect((screen.getByText(D.start).closest('button') as HTMLButtonElement).disabled).toBe(true)
  })

  it('שולח רק את מה שנבחר, מחכה להפקה ומציג כפתור הורדה', async () => {
    const calls: { url: string; body?: string }[] = []
    const seq = [
      { status: 'queued', file: null, parts: ['attendance', 'labels'] },
      { status: 'ok', file: { id: 9, name: 'הדפסה.pdf' }, examinees: 3, parts: ['attendance', 'labels'] },
    ]
    let i = 0
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body as string | undefined })
      return json(seq[Math.min(i++, seq.length - 1)])
    }))
    wrap(<DayPrintButton sessionId={4} />)
    fireEvent.click(screen.getByText(D.button))
    fireEvent.click(box(D.parts.signs))
    fireEvent.click(screen.getByText(D.start))
    await waitFor(() => expect(calls.length).toBeGreaterThanOrEqual(1))
    expect(calls[0].url).toContain('/makeup-sessions/4/day-print')
    expect(JSON.parse(calls[0].body!)).toEqual({ parts: ['attendance', 'labels'] })
    expect(await screen.findByText(D.download, undefined, { timeout: 6000 })).toBeTruthy()
    expect(screen.getByText(D.ready(3))).toBeTruthy()
  }, 10000)
})
