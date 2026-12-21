// @vitest-environment jsdom
// עוזרת חכמה לצוות (החלטה 1710): משפט ← מעבר לדף עם הערכים ב-state, שורת סיכום (מולאו / לא נמצאו),
// הודעה בלי מעבר כשאין דף, ו"העוזרת לא זמינה כרגע" כשהשרת מחזיר 503.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AssistantBox, { AssistantSummary } from './AssistantBox'
import { applyAssistantPrefill, navState } from '../assistant'
import { emptyEventForm } from '../eventForm'
import { T } from '../texts'

const A = T.assistant
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

function Where() {
  const loc = useLocation()
  const st = loc.state as any
  return <div data-testid="where">{loc.pathname}|{st?.prefill ?? ''}|{st?.assistantEvent ? JSON.stringify(st.assistantEvent) : ''}</div>
}

function setup(answer: Response) {
  const calls: { url: string; body: any }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url: String(url), body: init?.body ? JSON.parse(String(init.body)) : null })
    return answer.clone()
  }))
  render(
    <MemoryRouter initialEntries={['/home']}>
      <AssistantBox />
      <AssistantSummary />
      <Routes><Route path="*" element={<Where />} /></Routes>
    </MemoryRouter>,
  )
  return calls
}

const ask = (text: string) => {
  fireEvent.click(screen.getByRole('button', { name: new RegExp(A.open) }))
  fireEvent.change(screen.getByRole('textbox', { name: A.label }), { target: { value: text } })
  fireEvent.click(screen.getByRole('button', { name: A.send }))
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const EVENT = {
  action: 'create_event', link: '/events/new', message: 'פתחתי טופס אירוע חדש.',
  prefill: { type: 'internal_exam', subject_id: 1, title: 'לקויות למידה', group: 'specialization:3', date: '2030-01-15', time: '10:00' },
  filled: ['סוג', 'מקצוע', 'קבוצה', 'תאריך', 'שעה'], missing: ['מורה'],
}

describe('עוזרת חכמה', () => {
  it('שולחת רק את המשפט, ועוברת לטופס עם הערכים ב-state ושורת סיכום', async () => {
    const calls = setup(json(EVENT))
    ask('לקבוע מבחן בלקויות למידה ביום שלישי בעשר')
    await waitFor(() => expect(screen.getByTestId('where').textContent).toContain('/events/new|'))
    expect(calls[0].url).toContain('/api/assistant')
    expect(calls[0].body).toEqual({ text: 'לקבוע מבחן בלקויות למידה ביום שלישי בעשר' })
    expect(screen.getByTestId('where').textContent).toContain('"group":"specialization:3"')
    expect(screen.queryByRole('dialog')).toBeNull()
    const summary = screen.getByTestId('assistant-summary').textContent || ''
    expect(summary).toContain(A.filled(EVENT.filled))
    expect(summary).toContain(A.missing(['מורה']))
    fireEvent.click(screen.getByRole('button', { name: A.dismiss }))
    expect(screen.queryByTestId('assistant-summary')).toBeNull()
  })

  it('חיפוש תלמידה: prefill כמחרוזת, כמו בחיפוש המהיר', async () => {
    setup(json({ action: 'find_student', link: '/secretary/students', message: 'פתחתי', prefill: { search: 'שרה כהן' }, filled: ['תלמידה'], missing: [] }))
    ask('איפה הפרטים של שרה כהן')
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/secretary/students|שרה כהן|'))
  })

  it('בלי דף מתאים: ההודעה בחלונית, בלי מעבר', async () => {
    setup(json({ action: 'none', link: null, message: 'לא מצאתי דף מתאים מבין הדפים שלך.', prefill: null, filled: [], missing: ['דף'] }))
    ask('משהו')
    expect(await screen.findByText('לא מצאתי דף מתאים מבין הדפים שלך.')).toBeTruthy()
    expect(screen.getByTestId('where').textContent).toBe('/home||')
  })

  it('השרת מחזיר 503: "העוזרת לא זמינה כרגע", והמערכת נשארת במקום', async () => {
    setup(json({ code: 'assistant_unavailable', message_he: 'העוזרת לא זמינה כרגע' }, 503))
    ask('לקבוע מבחן')
    expect(await screen.findByText(A.unavailable)).toBeTruthy()
    expect(screen.getByTestId('where').textContent).toBe('/home||')
  })

  it('תקלת רשת: אותה הודעה', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('network') }))
    render(<MemoryRouter><AssistantBox /></MemoryRouter>)
    ask('לקבוע מבחן')
    expect(await screen.findByText(A.unavailable)).toBeTruthy()
  })

  it('עד 200 תווים עם מונה, ושורת ההסבר מתחת לתיבה', () => {
    setup(json({}))
    fireEvent.click(screen.getByRole('button', { name: new RegExp(A.open) }))
    const box = screen.getByRole('textbox', { name: A.label }) as HTMLTextAreaElement
    expect(box.maxLength).toBe(200)
    expect(screen.getByTestId('assistant-count').textContent).toBe(A.chars(0, 200))
    fireEvent.change(box, { target: { value: 'לקבוע מבחן' } })
    expect(screen.getByTestId('assistant-count').textContent).toBe(A.chars(10, 200))
    expect(screen.getByText('כתבי רק מה תרצי לעשות. אין צורך בפרטים אישיים של תלמידות.')).toBeTruthy()
    expect(box.getAttribute('aria-describedby')).toContain(screen.getByTestId('assistant-count').id)
  })

  it('השרת מחזיר 400 (ארוך מדי): ההודעה שלו, לא "לא זמינה"', async () => {
    setup(json({ code: 'text_too_long', message_he: 'אפשר לכתוב עד 200 תווים. כדאי לקצר את המשפט' }, 400))
    ask('לקבוע מבחן')
    expect(await screen.findByText('אפשר לכתוב עד 200 תווים. כדאי לקצר את המשפט')).toBeTruthy()
  })
})

describe('הערכים לטופס', () => {
  it('ממלא רק מה שמולא, ושאר ברירות המחדל נשארות', () => {
    const f = applyAssistantPrefill(emptyEventForm(), { type: 'submission', date: '2030-01-15', teacher_name: null, search: 'x' })
    expect(f.type).toBe('submission')
    expect(f.date).toBe('2030-01-15')
    expect(f.time).toBe(emptyEventForm().time)
    expect(f.teacher_name).toBe('')
    expect(applyAssistantPrefill(f, null)).toBe(f)
  })

  it('navState: ערכי אירוע רק ביצירת אירוע', () => {
    expect(navState({ ...EVENT }).assistantEvent).toEqual(EVENT.prefill)
    expect(navState({ ...EVENT, action: 'navigate', link: '/board', prefill: null }).assistantEvent).toBeUndefined()
  })
})
