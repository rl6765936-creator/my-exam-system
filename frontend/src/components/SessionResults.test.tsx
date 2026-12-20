// @vitest-environment jsdom
// תוצאות מועד השלמה והפקת ערכת (M5, #158): הזנה לפי ת"ז, "לא הגיעה" עם סיבה, תיקון עם נימוק, והפקת הערכה ברקע.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { KitButton, ResultActions, ResultsByIdCard, entryBody, kitPending, rowErrors } from './SessionResults'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const R = T.sessions.results
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
const wrap = (el: JSX.Element) => render(<ToastProvider>{el}</ToastProvider>)
const placed = { request_id: 5, student: 'שרה כהן', status: 'placed', result: null, correctable: false }

describe('עזרי הזנה', () => {
  it('שגיאות לפי שורה מגיעות מ-details.errors, ואחרת רשימה ריקה', () => {
    const e = new ApiError(400, 'יש שורות', 'results_invalid', { errors: [{ row: 2, message: 'חסרה סיבה לאי-הגעה' }] })
    expect(rowErrors(e)).toEqual([{ row: 2, message: 'חסרה סיבה לאי-הגעה' }])
    expect(rowErrors(new ApiError(400, 'x'))).toEqual([])
    expect(rowErrors(new Error('x'))).toEqual([])
  })

  it('הגוף לשרת: ת"ז בלי רווחים, וסיבה רק ל"לא הגיעה"', () => {
    expect(entryBody([
      { national_id: ' 123 ', result: 'passed', reason: 'שארית' },
      { national_id: '456', result: 'no_show', reason: ' מחלה ' },
    ])).toEqual({ items: [
      { national_id: '123', result: 'passed', reason: null },
      { national_id: '456', result: 'no_show', reason: 'מחלה' },
    ] })
  })

  it('ערכה בהפקה: בתור או רצה', () => {
    expect(kitPending({ status: 'queued', file: null })).toBe(true)
    expect(kitPending({ status: 'running', file: null })).toBe(true)
    expect(kitPending({ status: 'ok', file: { id: 1, name: 'a.pdf' } })).toBe(false)
    expect(kitPending(null)).toBe(false)
  })
})

describe('כפתורי תוצאה בשורה', () => {
  it('לפני יום המועד הכפתורים כבויים', () => {
    wrap(<ResultActions sessionId={1} x={placed} open={false} onDone={() => {}} />)
    expect((screen.getByText(R.passed) as HTMLButtonElement).disabled).toBe(true)
  })

  it('"עברה" נשלחת לשרת לפי מזהה בקשה', async () => {
    const f = vi.fn(async () => json({ entered: 1 }))
    vi.stubGlobal('fetch', f)
    const done = vi.fn()
    wrap(<ResultActions sessionId={9} x={placed} open onDone={done} />)
    fireEvent.click(screen.getByText(R.passed))
    await waitFor(() => expect(done).toHaveBeenCalled())
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toContain('/api/makeup-sessions/9/results')
    expect(JSON.parse(init.body as string)).toEqual({ items: [{ request_id: 5, result: 'passed', reason: null }] })
  })

  it('"לא הגיעה" דורשת סיבה לפני השליחה', async () => {
    const f = vi.fn(async () => json({ entered: 1 }))
    vi.stubGlobal('fetch', f)
    wrap(<ResultActions sessionId={9} x={placed} open onDone={() => {}} />)
    fireEvent.click(screen.getByText(R.noShow))
    const send = await screen.findByText(R.save)
    expect((send as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText(R.noShowReason), { target: { value: 'מחלה' } })
    fireEvent.click(send)
    await waitFor(() => expect(f).toHaveBeenCalled())
    expect(JSON.parse((f.mock.calls[0] as unknown as [string, RequestInit])[1].body as string).items[0]).toMatchObject({ result: 'no_show', reason: 'מחלה' })
  })

  it('תיקון: רק כשאפשר, ועם נימוק חובה', async () => {
    const f = vi.fn(async () => json({}))
    vi.stubGlobal('fetch', f)
    const x = { ...placed, status: 'passed', result: 'passed' as const, correctable: true }
    wrap(<ResultActions sessionId={9} x={x} open onDone={() => {}} />)
    fireEvent.click(screen.getByText(R.correct))
    const save = await screen.findByText(R.correctSave)
    expect((save as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText(R.correctReason), { target: { value: 'עברה בטעות' } })
    fireEvent.click(save)
    await waitFor(() => expect(f).toHaveBeenCalled())
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toContain('/results/5/correct')
    expect(JSON.parse(init.body as string)).toEqual({ result: 'failed', reason: 'עברה בטעות' })
  })

  it('תוצאה שאי אפשר לתקן: אין כפתור', () => {
    wrap(<ResultActions sessionId={9} x={{ ...placed, status: 'failed', result: 'failed', correctable: false }} open onDone={() => {}} />)
    expect(screen.queryByText(R.correct)).toBeNull()
  })
})

describe('הזנה לפי ת"ז', () => {
  it('מוסיפה שורות ושולחת הכול יחד, ושגיאה לפי שורה מוצגת ליד השורה', async () => {
    const f = vi.fn(async () => json({ code: 'results_invalid', message_he: 'יש שורות שלא ניתן להזין', details: { errors: [{ row: 1, message: 'התלמידה לא משובצת במועד הזה' }] } }, 400))
    vi.stubGlobal('fetch', f)
    wrap(<ResultsByIdCard sessionId={3} open onDone={() => {}} />)
    fireEvent.change(screen.getByLabelText(R.nid), { target: { value: '300000007' } })
    fireEvent.click(screen.getByText(R.add))
    fireEvent.click(screen.getByText(R.saveAll(1)))
    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(screen.getByRole('alert').textContent).toContain('לא משובצת')
    expect(JSON.parse((f.mock.calls[0] as unknown as [string, RequestInit])[1].body as string)).toEqual({ items: [{ national_id: '300000007', result: 'passed', reason: null }] })
  })

  it('לפני יום המועד: אי אפשר להוסיף', () => {
    wrap(<ResultsByIdCard sessionId={3} open={false} onDone={() => {}} />)
    expect(screen.getByText(R.notYet)).toBeTruthy()
    expect((screen.getByLabelText(R.nid) as HTMLInputElement).disabled).toBe(true)
  })
})

describe('ערכת PDF', () => {
  it('בקשה, המתנה בזמן ההפקה, ואז כפתור הורדה', async () => {
    const seq = [
      { status: 'none', file: null },
      { status: 'queued', file: null },
      { status: 'ok', file: { id: 77, name: 'ערכה.pdf' }, examinees: 2 },
    ]
    let i = 0
    vi.stubGlobal('fetch', vi.fn(async () => json(seq[Math.min(i++, seq.length - 1)])))
    wrap(<KitButton sessionId={4} />)
    const btn = await screen.findByText(R.kit)
    await waitFor(() => expect(i).toBeGreaterThanOrEqual(1))
    fireEvent.click(btn)
    expect(await screen.findByText(R.kitBusy)).toBeTruthy()
    expect(await screen.findByText(R.kitDownload, undefined, { timeout: 6000 })).toBeTruthy()
  }, 10000)
})
