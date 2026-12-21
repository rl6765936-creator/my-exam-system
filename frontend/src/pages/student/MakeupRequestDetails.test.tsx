// @vitest-environment jsdom
// החלטה 1680: בבקשת השלמה (DayDialog) יש אותם פרטים והערה כמו בבקשת דחייה, וחלונית "הבקשה נשלחה" אחרי שליחה.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../../texts'
import { ToastProvider } from '../../ui'
import { todayIso } from '../../dates'
import { DayDialog } from './MakeupDayPicker'
import { PostponeDetailsView } from './PostponeFields'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const M = T.makeups
const X = T.postponements
const KINDS = { 'שמחה משפחתית': 'family_event', 'מחלה': 'illness' }
const SLOT = { id: 7, date: '2027-01-10', time: '14:00', full: false }

function setup(onClose = vi.fn(), api?: { slots: string; request: string }) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') return json({ status: 'awaiting_eligibility' })
    if (String(url).includes('/slots')) {
      return json(api ? { slots: [SLOT], reasons: ['שמחה משפחתית', 'מחלה', 'אחר'], other_reason: 'אחר', detail_kinds: KINDS } : [SLOT])
    }
    return json({})
  })
  vi.stubGlobal('fetch', fetchMock)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ToastProvider>
    <DayDialog card={{ id: 1, subject: 'הלכה', next_action: 'request' }} mode="request" reasons={['שמחה משפחתית', 'מחלה', 'אחר']}
      other="אחר" detailKinds={KINDS} api={api} onClose={onClose} />
  </ToastProvider></QueryClientProvider>)
  return fetchMock
}
const posted = (f: ReturnType<typeof vi.fn>) => f.mock.calls.find((c) => c[1]?.method === 'POST')!
const noteBox = (dlg: HTMLElement) => within(dlg).getByRole('textbox', { name: new RegExp(X.note) }) as HTMLTextAreaElement

async function open() {
  const dlg = await screen.findByRole('dialog')
  await within(dlg).findByText(/14:00/)
  fireEvent.click(within(dlg).getByRole('button', { name: /14:00/ }))
  return dlg
}

describe('בקשת השלמה: פרטים לפי עילה', () => {
  it('שמחה משפחתית: שדות הפרטים והערה מופיעים, והשליחה חסומה עד שמילאה', async () => {
    const f = setup()
    const dlg = await open()
    expect(within(dlg).queryByTestId('pp-family')).toBeNull()
    fireEvent.click(within(dlg).getByRole('button', { name: 'שמחה משפחתית' }))
    expect(within(dlg).getByTestId('pp-family')).toBeTruthy()
    expect(within(dlg).getByText(X.kinship[1].examples)).toBeTruthy()
    const send = within(dlg).getByRole('button', { name: M.sendRequest }) as HTMLButtonElement
    expect(send.disabled).toBe(true)
    fireEvent.click(within(dlg).getByRole('button', { name: 'חתונה' }))
    fireEvent.change(within(dlg).getByLabelText(new RegExp(X.simchaDate)), { target: { value: '2027-01-05' } })
    expect(send.disabled).toBe(true) // חסרה קרבה
    fireEvent.click(within(dlg).getByRole('button', { name: new RegExp(X.kinship[2].name) }))
    fireEvent.change(noteBox(dlg), { target: { value: ' בעיר אחרת ' } })
    expect(send.disabled).toBe(false)
    fireEvent.click(send)
    await waitFor(() => expect(f.mock.calls.some((c) => c[1]?.method === 'POST')).toBe(true))
    expect(JSON.parse(posted(f)[1].body)).toMatchObject({ slot_id: 7, reason: 'שמחה משפחתית', details: { simcha_type: 'wedding', date: '2027-01-05', kinship: 2 }, note: 'בעיר אחרת' })
  })

  it('מחלה: מתאריך חובה ולא בעתיד; "אחר": הערה בלבד וטקסט חובה', async () => {
    setup()
    const dlg = await open()
    fireEvent.click(within(dlg).getByRole('button', { name: 'מחלה' }))
    expect(within(dlg).getByTestId('pp-illness')).toBeTruthy()
    const from = within(dlg).getByLabelText(new RegExp(X.illFrom)) as HTMLInputElement
    expect(from.max).toBe(todayIso())
    const send = within(dlg).getByRole('button', { name: M.sendRequest }) as HTMLButtonElement
    expect(send.disabled).toBe(true)
    fireEvent.change(from, { target: { value: todayIso() } })
    expect(send.disabled).toBe(false)
    fireEvent.click(within(dlg).getByRole('button', { name: 'אחר' }))
    expect(within(dlg).queryByTestId('pp-illness')).toBeNull()
    expect(noteBox(dlg)).toBeTruthy()
    expect(send.disabled).toBe(true) // "אחר" בלי טקסט
  })

  it('ההערה מוגבלת ל-500 תווים', async () => {
    setup()
    const dlg = await open()
    fireEvent.click(within(dlg).getByRole('button', { name: 'אחר' }))
    expect(noteBox(dlg).maxLength).toBe(500)
  })

  it('אחרי שליחה: חלונית "הבקשה נשלחה" עם פוקוס על "הבנתי", וסגירה סוגרת את הכול', async () => {
    const onClose = vi.fn()
    setup(onClose)
    const dlg = await open()
    fireEvent.click(within(dlg).getByRole('button', { name: 'אחר' }))
    fireEvent.change(within(dlg).getByRole('textbox', { name: 'כתבי את הסיבה' }), { target: { value: 'סיבה' } })
    fireEvent.click(within(dlg).getByRole('button', { name: M.sendRequest }))
    const popup = await screen.findByRole('dialog', { name: M.sentTitle })
    expect(popup.textContent).toContain(M.sentBody)
    const ok = within(popup).getByRole('button', { name: M.sentOk })
    expect(document.activeElement).toBe(ok)
    expect(onClose).not.toHaveBeenCalled()
    fireEvent.click(ok)
    expect(onClose).toHaveBeenCalled()
  })

  it('המזכירה בשם התלמידה: אותם שדות (סוג הפרטים מהשרת), בלי חלונית', async () => {
    const onClose = vi.fn()
    const f = setup(onClose, { slots: '/makeup-requests/duties/1/slots', request: '/makeup-requests/duties/1/request' })
    const dlg = await open()
    fireEvent.click(await within(dlg).findByRole('button', { name: 'שמחה משפחתית' }))
    expect(within(dlg).getByTestId('pp-family')).toBeTruthy()
    fireEvent.click(within(dlg).getByRole('button', { name: 'ברית' }))
    fireEvent.change(within(dlg).getByLabelText(new RegExp(X.simchaDate)), { target: { value: '2027-01-05' } })
    fireEvent.click(within(dlg).getByRole('button', { name: new RegExp(X.kinship[1].name) }))
    fireEvent.click(within(dlg).getByRole('button', { name: M.sendRequest }))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(screen.queryByRole('dialog', { name: M.sentTitle })).toBeNull()
    expect(posted(f)[0]).toContain('/makeup-requests/duties/1/request')
  })
})

describe('תצוגת הפרטים', () => {
  it('שמחה: סוג וקרבה, והערה', () => {
    const { container } = render(<PostponeDetailsView details={{ kind: 'family_event', simcha_type: 'brit', date: '2027-01-05', kinship: 3 }} note="הערה" />)
    expect(container.textContent).toContain('ברית')
    expect(container.textContent).toContain(X.kinship[3].name)
    expect(container.textContent).toContain('הערה: הערה')
  })
})
