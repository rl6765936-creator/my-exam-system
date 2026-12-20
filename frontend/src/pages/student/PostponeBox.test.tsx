// @vitest-environment jsdom
// בקשת דחייה בחלונית פרטי המבחן (P1, #161): כפתור, סטטוס במקומו, ביטול כשממתינה, הגשה חוזרת אחרי ביטול בלבד.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../../texts'
import { ToastProvider } from '../../ui'
import { PostponeBox, type PostponeState } from './PostponeBox'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const X = T.postponements
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const free: PostponeState = { show_button: true, can_submit: true, deadline_passed: false, deadline: '2027-01-10', request: null }

function setup(state: PostponeState) {
  const fetchMock = vi.fn(async () => json({ id: 5, status: 'pending', message: 'עד שתתקבל תשובה, המבחן מתקיים במועדו' }))
  vi.stubGlobal('fetch', fetchMock)
  const reload = vi.fn()
  render(<MemoryRouter><ToastProvider><PostponeBox eventId={9} state={state} reasons={['מחלה', 'אחר']} reload={reload} /></ToastProvider></MemoryRouter>)
  return { fetchMock, reload }
}

describe('בקשת דחייה בחלונית המבחן', () => {
  it('שולחת עילה מהרשימה', async () => {
    const { fetchMock, reload } = setup(free)
    fireEvent.click(screen.getByRole('button', { name: X.button }))
    const send = screen.getByRole('button', { name: X.send }) as HTMLButtonElement
    expect(send.disabled).toBe(true)
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'מחלה' } })
    expect(send.disabled).toBe(false)
    fireEvent.click(send)
    await waitFor(() => expect(reload).toHaveBeenCalled())
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(String(url)).toContain('/me/postpone')
    expect(JSON.parse(String(init?.body))).toEqual({ event_id: 9, reason: 'מחלה', reason_text: null })
  })

  it('"אחר" בלי טקסט חסום, וטקסט חופשי לבדו מספיק', () => {
    setup(free)
    fireEvent.click(screen.getByRole('button', { name: X.button }))
    const send = screen.getByRole('button', { name: X.send }) as HTMLButtonElement
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'אחר' } })
    expect(send.disabled).toBe(true)
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'נסיעה משפחתית' } })
    expect(send.disabled).toBe(false)
  })

  it('אחרי המועד האחרון הכפתור כבה וההסבר מציג את התאריך', () => {
    setup({ ...free, can_submit: false, deadline_passed: true })
    expect((screen.getByRole('button', { name: X.button }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText(/אפשר לבקש דחייה עד/)).toBeTruthy()
  })

  it('בקשה ממתינה: סטטוס במקום הכפתור, ואפשר לבטל', async () => {
    const { fetchMock, reload } = setup({ ...free, show_button: false, can_submit: false,
      request: { id: 5, status: 'pending', reason: 'מחלה' } })
    expect(screen.queryByRole('button', { name: X.button })).toBeNull()
    expect(screen.getByText(X.status.pending)).toBeTruthy()
    expect(screen.getByText(X.waiting)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: X.cancelRequest }))
    await waitFor(() => expect(reload).toHaveBeenCalled())
    expect(String((fetchMock.mock.calls as unknown as string[][])[0][0])).toContain('/me/postpone/5/cancel')
  })

  it('נדחתה: מוצג הנימוק, בלי כפתור ובלי ביטול', () => {
    setup({ ...free, show_button: false, can_submit: false,
      request: { id: 5, status: 'rejected', reason: 'מחלה', decision_note: 'אין אישור רפואי' } })
    expect(screen.getByText('אין אישור רפואי')).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('אושרה: קישור להשלמה, בלי ביטול', () => {
    setup({ ...free, show_button: false, can_submit: false, request: { id: 5, status: 'approved', reason: 'מחלה' } })
    expect(screen.getByRole('link', { name: X.toMakeup }).getAttribute('href')).toBe('/me/makeups')
    expect(screen.queryByRole('button', { name: X.cancelRequest })).toBeNull()
  })

  it('עברה להשלמה בלי בקשה (השלמת קודש בשרשרת): "עבר להשלמה" וקישור, בלי כפתור', () => {
    setup({ ...free, show_button: false, can_submit: false, moved_to_makeup: true })
    expect(screen.getByText(X.movedToMakeup)).toBeTruthy()
    expect(screen.getByRole('link', { name: X.toMakeup }).getAttribute('href')).toBe('/me/makeups')
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('אחרי ביטול הכפתור חוזר', () => {
    setup({ ...free, request: { id: 5, status: 'cancelled', reason: 'מחלה' } })
    expect(screen.getByRole('button', { name: X.button })).toBeTruthy()
  })
})
