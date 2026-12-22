// @vitest-environment jsdom
// עוזרת חכמה לצוות (החלטה 1740): משפט ← מעבר לדף עם הערכים ב-state, שורת סיכום (מולאו / לא נמצאו),
// הודעה בלי מעבר כשאין דף, ו"העוזרת לא זמינה כרגע" כשהשרת מחזיר 503.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AssistantBox, { AssistantDialog, AssistantSummary } from './AssistantBox'
import { applyAssistantPrefill, assistantExamples, navState } from '../assistant'
import { AuthCtx } from '../auth'
import { emptyEventForm } from '../eventForm'
import { T } from '../texts'

const A = T.assistant
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

function Where() {
  const loc = useLocation()
  const st = loc.state as any
  return <div data-testid="where">{loc.pathname}|{st?.prefill ?? ''}|{st?.assistantEvent ? JSON.stringify(st.assistantEvent) : ''}</div>
}

const HEALTH = { status: 'ok', env: 'local', assistant_enabled: true }

/** answer – התשובה ל-/api/assistant. /health מחזיר health (ברירת מחדל: העוזרת מוצגת). */
function setup(answer: Response | (() => Response), health: unknown = HEALTH) {
  const calls: { url: string; body: any }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (String(url).endsWith('/health')) return json(health)
    calls.push({ url: String(url), body: init?.body ? JSON.parse(String(init.body)) : null })
    return typeof answer === 'function' ? answer() : answer.clone()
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

const openBox = async () => fireEvent.click(await screen.findByRole('button', { name: new RegExp(A.open) }))

const ask = async (text: string) => {
  await openBox()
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
    await ask('לקבוע מבחן בלקויות למידה ביום שלישי בעשר')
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
    await ask('איפה הפרטים של שרה כהן')
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/secretary/students|שרה כהן|'))
  })

  it('בלי דף מתאים: ההודעה בחלונית, בלי מעבר', async () => {
    setup(json({ action: 'none', link: null, message: 'לא מצאתי דף מתאים מבין הדפים שלך.', prefill: null, filled: [], missing: ['דף'] }))
    await ask('משהו')
    expect(await screen.findByText('לא מצאתי דף מתאים מבין הדפים שלך.')).toBeTruthy()
    expect(screen.getByTestId('where').textContent).toBe('/home||')
  })

  it('השרת מחזיר 503: "העוזרת לא זמינה כרגע", והמערכת נשארת במקום', async () => {
    setup(json({ code: 'assistant_unavailable', message_he: 'העוזרת לא זמינה כרגע' }, 503))
    await ask('לקבוע מבחן')
    expect(await screen.findByText(A.unavailable)).toBeTruthy()
    expect(screen.getByTestId('where').textContent).toBe('/home||')
  })

  it('תקלת רשת: אותה הודעה', async () => {
    setup(() => { throw new TypeError('network') })
    await ask('לקבוע מבחן')
    expect(await screen.findByText(A.unavailable)).toBeTruthy()
  })

  it('עד 200 תווים עם מונה, ושורת ההסבר מתחת לתיבה', async () => {
    setup(json({}))
    await openBox()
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
    await ask('לקבוע מבחן')
    expect(await screen.findByText('אפשר לכתוב עד 200 תווים. כדאי לקצר את המשפט')).toBeTruthy()
  })

  it('השרת מחזיר 429 (יותר מדי בקשות): ההודעה שלו', async () => {
    setup(json({ code: 'too_many_requests', message_he: 'יותר מדי בקשות, אפשר לנסות שוב בעוד דקה' }, 429))
    await ask('לקבוע מבחן')
    expect(await screen.findByText('יותר מדי בקשות, אפשר לנסות שוב בעוד דקה')).toBeTruthy()
  })

  it.each([
    ['assistant_enabled=false (staging/production עם ספק הדמה)', { status: 'ok', assistant_enabled: false }],
    ['שרת ישן בלי השדה', { status: 'ok' }],
  ])('הכפתור לא מוצג: %s', async (_name, health) => {
    const calls = setup(json(EVENT), health)
    await waitFor(() => expect(vi.mocked(fetch)).toHaveBeenCalledWith(expect.stringMatching(/\/health$/)))
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByRole('button', { name: new RegExp(A.open) })).toBeNull()
    expect(calls).toEqual([])
  })
})

describe('דוגמאות בחלונית', () => {
  const EX = A.examples
  const renderAs = (roles: string[]) => {
    vi.stubGlobal('fetch', vi.fn(async () => json({})))
    render(
      <AuthCtx.Provider value={{ me: { roles } } as any}>
        <MemoryRouter><AssistantDialog onClose={() => {}} /></MemoryRouter>
      </AuthCtx.Provider>,
    )
  }
  const shown = () => Array.from(screen.getByTestId('assistant-examples').querySelectorAll('button')).map((b) => b.textContent)

  it('רק מפעולות שמותרות לה', () => {
    expect(assistantExamples({ roles: ['coordinator'] })).toEqual([EX.create_event, EX.navigate, EX.find_student])
    expect(assistantExamples({ roles: ['secretary'] })).toEqual([EX.create_event, EX.navigate, EX.find_student])
    expect(assistantExamples({ roles: ['super_role'] })).toEqual([EX.add_user])
    expect(assistantExamples({ roles: ['secretary', 'super_role'] }))
      .toEqual([EX.create_event, EX.navigate, EX.find_student, EX.add_user])
    expect(assistantExamples({ roles: ['student'] })).toEqual([])
    expect(assistantExamples(null)).toEqual([])
  })

  it('לחיצה ממלאת את התיבה ולא שולחת', () => {
    renderAs(['coordinator'])
    expect(shown()).toEqual([EX.create_event, EX.navigate, EX.find_student])
    fireEvent.click(screen.getByRole('button', { name: EX.navigate }))
    expect((screen.getByRole('textbox', { name: A.label }) as HTMLTextAreaElement).value).toBe(EX.navigate)
    expect(vi.mocked(fetch)).not.toHaveBeenCalled()
  })

  it('תפקיד-על: גם "משתמשת חדשה"', () => {
    renderAs(['coordinator', 'super_role'])
    expect(shown()).toEqual([EX.create_event, EX.navigate, EX.find_student, EX.add_user])
  })

  it('בלי פעולות מתאימות – בלי שורת דוגמאות', () => {
    renderAs(['student'])
    expect(screen.queryByTestId('assistant-examples')).toBeNull()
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
