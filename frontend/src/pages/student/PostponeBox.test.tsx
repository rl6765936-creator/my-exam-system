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
    fireEvent.click(screen.getByRole('button', { name: 'מחלה' }))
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
    fireEvent.click(screen.getByRole('button', { name: 'אחר' }))
    expect(send.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText(X.freeText), { target: { value: 'נסיעה משפחתית' } })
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

  describe('פרטים לפי עילה והערה (V5)', () => {
    const kinds = { 'שמחה משפחתית': 'family_event', 'אירוע משפחתי': 'family_event', 'מחלה': 'illness' }
    const withKinds: PostponeState = { ...free, detail_kinds: kinds }

    function open(reasons: string[]) {
      const fetchMock = vi.fn(async () => json({ id: 5, status: 'pending', message: 'עד שתתקבל תשובה, המבחן מתקיים במועדו' }))
      vi.stubGlobal('fetch', fetchMock)
      const reload = vi.fn()
      render(<MemoryRouter><ToastProvider><PostponeBox eventId={9} state={withKinds} reasons={reasons} reload={reload} /></ToastProvider></MemoryRouter>)
      fireEvent.click(screen.getByRole('button', { name: X.button }))
      return { fetchMock, reload }
    }
    const body = (fetchMock: ReturnType<typeof vi.fn>) => JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body))

    it('שמחה משפחתית: חובה סוג, תאריך וקרבה (עם דוגמאות), וההערה אופציונלית', async () => {
      const { fetchMock } = open(['שמחה משפחתית', 'אחר'])
      fireEvent.click(screen.getByRole('button', { name: 'שמחה משפחתית' }))
      const send = screen.getByRole('button', { name: X.send }) as HTMLButtonElement
      expect(screen.getByTestId('pp-family')).toBeTruthy()
      expect(send.disabled).toBe(true)
      // ארבע רמות, כל אחת עם הדוגמאות שלה
      for (const n of [1, 2, 3, 4]) expect(screen.getByRole('button', { name: new RegExp(X.kinship[n].name) }).textContent).toContain(X.kinship[n].examples)
      fireEvent.click(screen.getByRole('button', { name: X.simchaTypes.wedding }))
      fireEvent.change(screen.getByLabelText(X.simchaDate), { target: { value: '2027-01-12' } })
      expect(send.disabled).toBe(true)
      fireEvent.click(screen.getByRole('button', { name: new RegExp(X.kinship[2].name) }))
      expect(send.disabled).toBe(false)
      fireEvent.change(screen.getByLabelText(new RegExp(X.note)), { target: { value: 'עוד מבחן ביום אחרי' } })
      fireEvent.click(send)
      await waitFor(() => expect(fetchMock).toHaveBeenCalled())
      expect(body(fetchMock)).toEqual({ event_id: 9, reason: 'שמחה משפחתית', reason_text: null,
        details: { simcha_type: 'wedding', date: '2027-01-12', kinship: 2 }, note: 'עוד מבחן ביום אחרי' })
    })

    it('התווית "אירוע משפחתי" מתנהגת אותו דבר, ו"אחר" בסוג השמחה מחייב טקסט קצר', () => {
      open(['אירוע משפחתי'])
      fireEvent.click(screen.getByRole('button', { name: 'אירוע משפחתי' }))
      fireEvent.click(screen.getByRole('button', { name: X.simchaTypes.other }))
      fireEvent.change(screen.getByLabelText(X.simchaDate), { target: { value: '2027-01-12' } })
      fireEvent.click(screen.getByRole('button', { name: new RegExp(X.kinship[1].name) }))
      const send = screen.getByRole('button', { name: X.send }) as HTMLButtonElement
      expect(send.disabled).toBe(true)
      fireEvent.change(screen.getByLabelText(X.simchaOther), { target: { value: 'אירוסין' } })
      expect(send.disabled).toBe(false)
    })

    it('מחלה: חובה "מתאריך", "עד תאריך" אופציונלי ולא לפני "מתאריך"', async () => {
      const { fetchMock } = open(['מחלה', 'אחר'])
      fireEvent.click(screen.getByRole('button', { name: 'מחלה' }))
      const send = screen.getByRole('button', { name: X.send }) as HTMLButtonElement
      expect(screen.getByTestId('pp-illness')).toBeTruthy()
      expect(send.disabled).toBe(true)
      fireEvent.change(screen.getByLabelText(X.illFrom), { target: { value: '2026-12-05' } })
      expect(send.disabled).toBe(false)
      fireEvent.change(screen.getByLabelText(X.illTo), { target: { value: '2026-12-03' } })
      expect(send.disabled).toBe(true)
      fireEvent.change(screen.getByLabelText(X.illTo), { target: { value: '2026-12-07' } })
      fireEvent.click(send)
      await waitFor(() => expect(fetchMock).toHaveBeenCalled())
      expect(body(fetchMock).details).toEqual({ from: '2026-12-05', to: '2026-12-07' })
      expect(body(fetchMock).note).toBeUndefined()
    })

    it('מחלה: תאריך בעתיד חוסם את השליחה, והשדות מוגבלים להיום', () => {
      open(['מחלה'])
      fireEvent.click(screen.getByRole('button', { name: 'מחלה' }))
      const from = screen.getByLabelText(X.illFrom) as HTMLInputElement
      expect(from.max).toMatch(/^\d{4}-\d{2}-\d{2}$/)
      fireEvent.change(from, { target: { value: '2999-01-01' } })
      expect((screen.getByRole('button', { name: X.send }) as HTMLButtonElement).disabled).toBe(true)
    })

    it('עילה אחרת: בלי שדות חובה, רק הערה אופציונלית', () => {
      open(['מחלה', 'התנגשות עם מבחן אחר'])
      fireEvent.click(screen.getByRole('button', { name: 'התנגשות עם מבחן אחר' }))
      expect(screen.queryByTestId('pp-family')).toBeNull()
      expect(screen.queryByTestId('pp-illness')).toBeNull()
      expect((screen.getByRole('button', { name: X.send }) as HTMLButtonElement).disabled).toBe(false)
      expect(screen.getByLabelText(new RegExp(X.note))).toBeTruthy()
    })

    it('אחרי שליחה מוצלחת נפתחת חלונית "הבקשה נשלחה" עם הטקסט וכפתור "הבנתי"', async () => {
      open(['התנגשות עם מבחן אחר'])
      fireEvent.click(screen.getByRole('button', { name: 'התנגשות עם מבחן אחר' }))
      fireEvent.click(screen.getByRole('button', { name: X.send }))
      const dlg = await screen.findByRole('dialog', { name: X.sentTitle })
      expect(dlg.textContent).toContain(X.sentBody)
      fireEvent.click(screen.getByRole('button', { name: X.sentOk }))
      expect(screen.queryByRole('dialog')).toBeNull()
    })

    it('בקשה ממתינה מציגה את הפרטים וההערה', () => {
      setup({ ...free, show_button: false, can_submit: false, request: { id: 5, status: 'pending', reason: 'מחלה',
        details: { kind: 'illness', from: '2026-12-05' }, note: 'הערה שלי' } })
      expect(screen.getByTestId('pp-view').textContent).toContain('הערה שלי')
    })
  })
})
