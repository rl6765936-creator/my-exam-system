// @vitest-environment jsdom
// עוזרת חכמה לצוות (החלטה 1740): חלונית שיחה. משפט פתיחה מהשרת; המשפט הראשון ל-POST /api/assistant, ומשם – בלי
// AI: שאלה על שדה חסר, אפשרות אחת שמולאה לבד, סיכום עם בדיקת ההתנגשויות, "פתחי את הטופס", "לשנות משהו",
// "התחילי מחדש", בחירת תלמידה, ת"ז לבדיקת חובות. השיחה לא נשמרת (סגירה מוחקת, בלי localStorage).
import { StrictMode } from 'react'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AssistantBox, { AssistantSummary } from './AssistantBox'
import { applyAssistantPrefill, navState, startValues } from '../assistant'
import { emptyEventForm } from '../eventForm'
import { T } from '../texts'
import css from '../assistant.css?raw'

const A = T.assistant
const C = A.chat
const HELLO = 'שלום מרים! אני יכולה לעזור לך לפתוח טופס אירוע ממולא ולעבור לדפים במערכת. מה תרצי?'
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

function Where() {
  const loc = useLocation()
  const st = loc.state as any
  return <div data-testid="where">{loc.pathname}|{st?.prefill ?? ''}|{st?.assistantEvent ? JSON.stringify(st.assistantEvent) : ''}|{st?.assistantScroll ? 'scroll' : ''}</div>
}

const HEALTH = { status: 'ok', env: 'local', assistant_enabled: true }
type Handler = Response | ((body: any) => Response)
type Call = { path: string; body: any }

/** handlers – לפי הנתיב אחרי /api (למשל '/assistant/event-step'). רשימה – תשובה אחת לכל קריאה, לפי הסדר. */
function setup(handlers: Record<string, Handler | Handler[]>, health: unknown = HEALTH) {
  const calls: Call[] = []
  const queues: Record<string, Handler[]> = {}
  for (const [k, v] of Object.entries(handlers)) queues[k] = Array.isArray(v) ? [...v] : [v]
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (String(url).endsWith('/health')) return json(health)
    const path = String(url).replace(/^.*?\/api/, '')
    const body = init?.body ? JSON.parse(String(init.body)) : null
    calls.push({ path, body })
    if (path === '/assistant/hello' && !queues[path]) return json({ message: HELLO })
    const q = queues[path]
    if (!q?.length) throw new Error('unexpected ' + path)
    const h = q.length > 1 ? q.shift()! : q[0]
    return typeof h === 'function' ? h(body) : h.clone()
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

const robot = () => screen.findByRole('button', { name: A.open })
const openBox = async () => {
  fireEvent.click(await robot())
  await screen.findByText(HELLO)
}
const type = (text: string) => {
  fireEvent.change(screen.getByRole('textbox'), { target: { value: text } })
  fireEvent.click(screen.getByRole('button', { name: A.send }))
}
const ask = async (text: string) => {
  await openBox()
  type(text)
}
const where = () => screen.getByTestId('where').textContent || ''

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const reply = (r: Record<string, unknown>) => ({ link: null, prefill: null, filled: [], missing: [], message: '', choices: [], ask_nid: false, ...r })
const CREATE = reply({ action: 'create_event', link: '/events/new', prefill: { type: 'internal_exam', time: '10:00' }, filled: ['סוג', 'שעה'], missing: ['מקצוע'] })

const ask_ = (field: string, key: string, options: { value: string | number; label: string | null }[], optional = false, reason: string | null = null) =>
  ({ field, key, options, optional, reason, reason_text: null })
const stepOut = (values: Record<string, unknown>, extra: Record<string, unknown>) => ({ values, skipped: [], auto: [], ask: null, summary: null, ...extra })

const SUMMARY = {
  items: [{ field: 'type', value: 'מבחן פנימי' }, { field: 'subject', value: 'לקויות למידה' }, { field: 'group', value: 'חינוך מיוחד' },
    { field: 'date', value: '2030-01-15' }, { field: 'time', value: null }, { field: 'duration', value: null }],
  check: { status: 'free', findings: [], approvers: [], own_clash: false, alternatives: [], same_day_hint: false, exceptional_day: false },
  prefill: { type: 'internal_exam', subject_id: 1, title: 'לקויות למידה', group: 'specialization:3', date: '2030-01-15', time: '10:00' },
  changeable: ['type', 'subject', 'group', 'date', 'time', 'duration'],
}
const V1 = { type: 'internal_exam', time: '10:00' }
const V2 = { ...V1, subject_id: 1, title: 'לקויות למידה', group: 'specialization:3' }
const V3 = { ...V2, date: '2030-01-15' }

describe('עוזרת חכמה: פתיחה ופעולות מיידיות', () => {
  it('משפט הפתיחה מהשרת, בלי כפתורי דוגמאות', async () => {
    const calls = setup({})
    await openBox()
    expect(calls[0].path).toBe('/assistant/hello')
    expect(screen.queryByTestId('assistant-examples')).toBeNull()
  })

  it('מעבר לדף: מיד, עם ה-state, בלי שאלות', async () => {
    setup({ '/assistant': json(reply({ action: 'navigate', link: '/postpone', message: 'עברתי לדף' })) })
    await ask('איפה מאשרים בקשות דחייה')
    await waitFor(() => expect(where()).toContain('/postpone|'))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByTestId('assistant-summary').textContent).toContain('עברתי לדף')
  })

  it('חיפוש תלמידה עם תוצאה אחת: ישר לדף, prefill כמחרוזת', async () => {
    setup({ '/assistant': json(reply({ action: 'find_student', link: '/secretary/students', prefill: { search: 'שרה כהן' }, filled: ['תלמידה'] })) })
    await ask('איפה הפרטים של שרה כהן')
    await waitFor(() => expect(where()).toBe('/secretary/students|שרה כהן||'))
  })

  it('כמה תלמידות: בחירה עם הכיתה ליד כל שם, ואז מעבר', async () => {
    setup({ '/assistant': json(reply({
      action: 'find_student', link: '/coordinator/makeup-lookup', message: 'מצאתי כמה תלמידות. באיזו מהן מדובר?',
      choices: [{ label: 'שרה כהן', sub: 'שנה א׳ – כיתה 1', search: '000000018' }, { label: 'שרה כהן', sub: 'שנה ב׳ – כיתה 2', search: '000000026' }],
    })) })
    await ask('החובות של שרה כהן')
    expect(await screen.findByText('מצאתי כמה תלמידות. באיזו מהן מדובר?')).toBeTruthy()
    expect(screen.getByText(/שנה ב׳ – כיתה 2/)).toBeTruthy()
    expect(where()).toBe('/home|||')
    fireEvent.click(screen.getByText(/שנה ב׳ – כיתה 2/).closest('button')!)
    await waitFor(() => expect(where()).toBe('/coordinator/makeup-lookup|000000026||'))
  })

  it('בדיקת חובות בלי ת"ז: שואלת, והת"ז נשלחת לשרת (לא ל-AI) ומוצגת מוסתרת', async () => {
    const calls = setup({
      '/assistant': json(reply({ action: 'check_debts', ask_nid: true })),
      '/assistant/student-debts': json(reply({ action: 'check_debts', link: '/coordinator/makeup-lookup', prefill: { search: '123456782' } })),
    })
    await ask('מה החובות')
    expect(await screen.findByText(C.askNid)).toBeTruthy()
    type('123456782')
    await waitFor(() => expect(where()).toBe('/coordinator/makeup-lookup|123456782||'))
    expect(calls.filter((c) => c.path === '/assistant')).toHaveLength(1)
    expect(calls.find((c) => c.path === '/assistant/student-debts')!.body).toEqual({ national_id: '123456782' })
  })

  it('ת"ז בבועה – מוסתרת', async () => {
    setup({
      '/assistant': json(reply({ action: 'check_debts', ask_nid: true })),
      '/assistant/student-debts': json(reply({ action: 'none', message: 'בדקתי' })),
    })
    await ask('מה החובות')
    await screen.findByText(C.askNid)
    type('123456782')
    await screen.findByText('בדקתי')
    expect(screen.getByTestId('assistant-chat').textContent).toContain('*****6782')
    expect(screen.getByTestId('assistant-chat').textContent).not.toContain('123456782')
  })

  it('בלי דף מתאים: ההודעה בשיחה, בלי מעבר', async () => {
    setup({ '/assistant': json(reply({ action: 'none', message: 'לא מצאתי דף מתאים מבין הדפים שלך.', missing: ['דף'] })) })
    await ask('משהו')
    expect(await screen.findByText('לא מצאתי דף מתאים מבין הדפים שלך.')).toBeTruthy()
    expect(where()).toBe('/home|||')
  })

  it.each([
    ['503', json({ code: 'assistant_unavailable', message_he: 'העוזרת לא זמינה כרגע' }, 503), A.unavailable],
    ['400', json({ code: 'text_too_long', message_he: 'אפשר לכתוב עד 200 תווים. כדאי לקצר את המשפט' }, 400), 'אפשר לכתוב עד 200 תווים. כדאי לקצר את המשפט'],
    ['429', json({ code: 'too_many_requests', message_he: 'יותר מדי בקשות, אפשר לנסות שוב בעוד דקה' }, 429), 'יותר מדי בקשות, אפשר לנסות שוב בעוד דקה'],
  ])('השרת מחזיר %s: ההודעה המתאימה, והמערכת נשארת במקום', async (_s, res, text) => {
    setup({ '/assistant': res })
    await ask('לקבוע מבחן')
    expect(await screen.findByText(text)).toBeTruthy()
    expect(where()).toBe('/home|||')
  })

  it('תקלת רשת: "העוזרת לא זמינה כרגע"', async () => {
    setup({ '/assistant': () => { throw new TypeError('network') } })
    await ask('לקבוע מבחן')
    expect(await screen.findByText(A.unavailable)).toBeTruthy()
  })

  it('עד 200 תווים, בלי מונה ובלי שורות הסבר; placeholder "כתבי כאן…"', async () => {
    setup({})
    await openBox()
    const box = screen.getByRole('textbox', { name: A.label }) as HTMLTextAreaElement
    expect(box.maxLength).toBe(200)
    expect(box.placeholder).toBe('כתבי כאן…')
    fireEvent.change(box, { target: { value: 'לקבוע מבחן' } })
    expect(screen.queryByTestId('assistant-count')).toBeNull()
    expect(box.getAttribute('aria-describedby')).toBeNull()
  })

  it.each([
    ['assistant_enabled=false (staging/production עם ספק הדמה)', { status: 'ok', assistant_enabled: false }],
    ['שרת ישן בלי השדה', { status: 'ok' }],
  ])('הכפתור לא מוצג: %s', async (_name, health) => {
    const calls = setup({}, health)
    await waitFor(() => expect(vi.mocked(fetch)).toHaveBeenCalledWith(expect.stringMatching(/\/health$/)))
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByRole('button', { name: A.open })).toBeNull()
    expect(screen.queryByTestId('assistant-dock')).toBeNull()
    expect(calls).toEqual([])
  })
})

describe('עוזרת חכמה: הכפתור הצף והחלונית', () => {
  it('כפתור עגול עם אייקון רובוט (SVG, לא אימוג\'י), aria-label ותווית "העוזרת"; לא מוצג בהדפסה', async () => {
    setup({})
    const fab = await robot()
    expect(fab.className).toBe('as-fab')
    expect(fab.getAttribute('aria-label')).toBe(A.open)
    expect(fab.querySelector('svg')).toBeTruthy()
    expect(fab.textContent).toBe('') // בלי אימוג'י או טקסט בתוך הכפתור
    expect(fab.getAttribute('aria-expanded')).toBe('false')
    const dock = screen.getByTestId('assistant-dock')
    expect(dock.classList.contains('no-print')).toBe(true)
    expect(dock.querySelector('.as-fab-label')!.textContent).toBe(A.open)
    expect(dock.closest('header')).toBeNull() // לא בסרגל העליון
  })

  it('מיקום ועיצוב ב-assistant.css: קבוע בפינה השמאלית התחתונה, 56px, צבעי המערכת, מעל ההודעות, ומסך צר', () => {
    const rule = (sel: string) => css.match(new RegExp(`(^|\\n)${sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')} \\{([^}]*)\\}`))?.[2] ?? ''
    expect(rule('.as-dock')).toMatch(/position: fixed; left: 24px; bottom: 24px/)
    const fab = rule('.as-fab')
    expect(fab).toMatch(/width: 56px; height: 56px; border-radius: 50%/)
    expect(fab).toContain('border: 2px solid var(--d-ink); background: var(--d-yellow)')
    expect(rule('.as-fab-label')).toContain('padding: 5px 10px; border-radius: 8px; font-size: 12px')
    expect(css).toMatch(/\.as-fab:hover \+ \.as-fab-label, \.as-fab:focus-visible \+ \.as-fab-label \{ opacity: 1; \}/)
    expect(css).toMatch(/\.toast-wrap \{ bottom: calc\(24px \+ 56px \+ 16px\); \}/) // ההודעות מעל הכפתור, בלי חפיפה
    const panel = rule('.as-panel')
    expect(panel).toMatch(/position: absolute; left: 0; bottom: calc\(100% \+ 12px\); width: 340px/)
    expect(panel).toContain('max-height: 70vh')
    expect(panel).toContain('overflow: hidden')
    expect(panel).toContain('border: 1.5px solid var(--d-ink); border-radius: 14px; background: #fff')
    expect(rule('.as-head')).toContain('padding: 10px 12px; background: var(--d-ink); color: #fff; font-size: 14px')
    expect(rule('.as-ai')).toContain('font-size: 11px; font-weight: 500')
    expect(rule('.as-chat')).toMatch(/overflow-y: auto/)
    expect(rule('.as-chat')).toContain('gap: 8px; padding: 12px')
    expect(rule('.as-bot')).toContain('border-radius: 10px 10px 10px 2px')
    expect(rule('.as-me')).toContain('background: #FFE58A; color: #3D2C00; border: 0; border-radius: 10px 10px 2px 10px')
    expect(rule('.as-option')).toContain('padding: 4px 9px')
    expect(rule('.as-option')).toContain('border: 1px solid var(--d-ink); border-radius: 7px')
    expect(rule('.as-send')).toContain('border: 0; border-radius: 7px; background: var(--d-ink); color: #fff')
    // שטח לחיצה של 44px לגובה בכפתורים שנראים קטנים
    expect(rule('.as-icon-btn::before')).toContain('inset: -10px') // 24 + 2·10
    expect(rule('.as-option::before')).toContain('inset: -7px 0')
    expect(css).toMatch(/@media \(max-width: 700px\) \{\s*\.as-panel \{ position: fixed; left: 0; right: 0;/)
    expect(css).toMatch(/@media print \{\s*\.as-dock \{ display: none !important; \}/)
  })

  it('לחיצה פותחת חלונית צמודה עם כותרת "העוזרת", תגית AI וסגירה; הפוקוס בתיבת הכתיבה; לחיצה נוספת סוגרת', async () => {
    setup({})
    await openBox()
    const fab = await robot()
    const panel = screen.getByRole('dialog', { name: A.open })
    expect(panel.getAttribute('aria-modal')).toBeNull() // לא מודאלית: בלי שכבת רקע
    expect(document.querySelector('.overlay')).toBeNull()
    expect(fab.getAttribute('aria-expanded')).toBe('true')
    expect(fab.getAttribute('aria-controls')).toBe(panel.id)
    expect(panel.querySelector('.as-ai')!.textContent).toBe(A.ai)
    expect(screen.getByRole('button', { name: A.close })).toBeTruthy()
    expect(document.activeElement).toBe(screen.getByRole('textbox', { name: A.label }))
    fireEvent.click(fab)
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(fab.getAttribute('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(fab)
  })

  it('Escape סוגר, והפוקוס חוזר לרובוט', async () => {
    setup({})
    await openBox()
    fireEvent.keyDown(screen.getByRole('textbox', { name: A.label }), { key: 'Escape' })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(document.activeElement).toBe(await robot())
  })

  it('כפתור הסגירה (X) סוגר, והפוקוס חוזר לרובוט', async () => {
    setup({})
    await openBox()
    fireEvent.click(screen.getByRole('button', { name: A.close }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(document.activeElement).toBe(await robot())
  })

  it('שורת הכתיבה: רק התיבה ו"שליחה". "התחילי מחדש" – כפתור אייקון בכותרת, ליד ה-X', async () => {
    setup({})
    await openBox()
    const form = screen.getByRole('textbox', { name: A.label }).closest('form')!
    expect([...form.children].map((e) => e.tagName)).toEqual(['TEXTAREA', 'BUTTON'])
    const restart = screen.getByRole('button', { name: C.restart })
    expect(restart.getAttribute('title')).toBe(C.restart)
    expect(restart.textContent).toBe('')
    const head = restart.closest('header')!
    expect([...head.children].map((e) => e.className)).toEqual(['as-ai', 'as-title', 'as-icon-btn as-restart', 'as-icon-btn as-close'])
    expect(head.children[1].textContent).toBe(A.open) // "העוזרת" מיד אחרי תגית ה-AI
  })

  it('CSS: תיבה בשורה אחת (34px) שגדלה עד 3 שורות, "שליחה" באותו גובה ובאמצע, וכותרת לבנה', () => {
    const rule = (sel: string) => css.match(new RegExp(`(^|\\n)${sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')} \\{([^}]*)\\}`))?.[2] ?? ''
    const box = rule('.as-input')
    expect(box).toContain('resize: none')
    expect(box).toContain('height: 34px; min-height: 34px; max-height: calc(3 * 13px * 1.5 + 12px + 2px); overflow-y: auto')
    expect(rule('.as-send')).toContain('height: 34px')
    expect(rule('.as-form')).toContain('align-items: center')
    // חזק מ-.staff-ui h2 (design-staff.css), שצבע את הכותרת בכהה
    expect(rule('.as-head .as-title')).toContain('font-size: 14px')
    expect(rule('.as-head .as-title')).toContain('color: #fff')
  })

  it('Enter שולח, Shift+Enter לא (יורד שורה); התיבה בשורה אחת', async () => {
    const calls = setup({ '/assistant': json(reply({ action: 'none', message: 'נשלח' })) })
    await openBox()
    const box = screen.getByRole('textbox', { name: A.label }) as HTMLTextAreaElement
    expect(box.rows).toBe(1)
    fireEvent.change(box, { target: { value: 'שורה' } })
    expect(fireEvent.keyDown(box, { key: 'Enter', shiftKey: true })).toBe(true) // לא בוטל: ברירת המחדל – שורה חדשה
    expect(calls.filter((c) => c.path === '/assistant')).toHaveLength(0)
    fireEvent.keyDown(box, { key: 'Enter' })
    expect(await screen.findByText('נשלח')).toBeTruthy()
    expect(calls.filter((c) => c.path === '/assistant')).toHaveLength(1)
  })
})

describe('עוזרת חכמה: לא שואלת שוב על מה שכבר נכתב', () => {
  it('התאמה קרובה מהמשפט הראשון: "כתבת X, ומילאתי Y", ו-said עובר לשרת', async () => {
    const calls = setup({
      '/assistant': json({ ...CREATE, missing: [], near: [{ field: 'subject', said: 'לקויות', label: 'לקויות למידה' }], said: { subject: null, group: "שנה ב'" } }),
      '/assistant/event-step': json(stepOut(V1, { ask: ask_('subject', 'subject_id', [{ value: 1, label: 'לקויות למידה' }]) })),
    })
    await ask('לקבוע מבחן')
    expect(await screen.findByText(C.autoSaid('לקויות', C.fields.subject, 'לקויות למידה'))).toBeTruthy()
    await screen.findByText(C.ask.subject)
    expect(calls.find((c) => c.path === '/assistant/event-step')!.body).toEqual({ values: V1, skipped: [], said: { group: "שנה ב'" } })
  })

  it('כמה התאמות: "כתבת..., לאיזו מהן התכוונת?" עם הקרובות בלבד, ו"אחרת" מציגה את כל הרשימה', async () => {
    const near = [{ value: 'home_class:3', label: "שנה ב' – כיתה 1" }, { value: 'home_class:4', label: "שנה ב' – כיתה 2" }]
    const all = [{ value: 'home_class:1', label: "שנה א' – כיתה 1" }, ...near]
    const calls = setup({
      '/assistant': json({ ...CREATE, missing: [], said: { subject: null, group: "שנה ב'" } }),
      '/assistant/event-step': [
        json(stepOut(V1, { ask: { ...ask_('group', 'group', near, false, 'ambiguous'), said: "שנה ב'", all_options: all } })),
        json(stepOut({ ...V1, group: 'home_class:4' }, { ask: ask_('date', 'date', []) })),
      ],
    })
    await ask("מבחן לשנה ב'")
    expect(await screen.findByText(C.whichOne("שנה ב'"))).toBeTruthy()
    expect(screen.queryByText(C.ask.group)).toBeNull()
    expect(screen.queryByRole('button', { name: "שנה א' – כיתה 1" })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: C.otherOption }))
    expect(screen.getByRole('button', { name: "שנה א' – כיתה 1" })).toBeTruthy()
    expect(screen.queryByRole('button', { name: C.otherOption })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: "שנה ב' – כיתה 2" }))
    await screen.findByText(C.noFreeDay)
    expect(calls.at(-1)!.body).toEqual({ values: { ...V1, group: 'home_class:4' }, skipped: [] })
  })

  it('התאמה קרובה אחת בשיחה: "כתבת X, ומילאתי Y" במקום "האפשרות היחידה"', async () => {
    setup({
      '/assistant': json(CREATE),
      '/assistant/event-step': json(stepOut(V2, { auto: [{ field: 'group', label: "שנה ב' – כיתה 1", said: "שנה ב'" }], ask: ask_('date', 'date', []) })),
    })
    await ask('לקבוע מבחן')
    expect(await screen.findByText(C.autoSaid("שנה ב'", C.fields.group, "שנה ב' – כיתה 1"))).toBeTruthy()
  })
})

describe('עוזרת חכמה: שיחה ליצירת אירוע', () => {
  const flow = () => setup({
    '/assistant': json(CREATE),
    '/assistant/event-step': [
      json(stepOut(V1, { ask: ask_('subject', 'subject_id', [{ value: 1, label: 'לקויות למידה' }, { value: 2, label: 'דידקטיקה' }]) })),
      json(stepOut(V2, { auto: [{ field: 'group', label: 'חינוך מיוחד' }], ask: ask_('date', 'date', [{ value: '2030-01-15', label: null }]) })),
      json(stepOut(V3, { ask: ask_('duration', 'duration_hours', [{ value: 1, label: null }], true) })),
      json(stepOut(V3, { skipped: ['duration'], summary: SUMMARY })),
    ],
  })

  it('שואלת על שדה חסר, מדלגת על אפשרות אחת, מסכמת ופותחת את הטופס – בלי שמירה', async () => {
    const calls = flow()
    await ask('לקבוע מבחן בעשר')
    expect(await screen.findByText(C.notFound(['מקצוע']))).toBeTruthy()
    expect(await screen.findByText(C.ask.subject)).toBeTruthy()
    // המשפט הראשון ל-AI, ומשם רק event-step עם הערכים מהמשפט
    expect(calls.find((c) => c.path === '/assistant/event-step')!.body).toEqual({ values: { type: 'internal_exam', time: '10:00' }, skipped: [] })
    fireEvent.click(screen.getByRole('button', { name: 'לקויות למידה' }))
    expect(await screen.findByText(C.auto(C.fields.group, 'חינוך מיוחד'))).toBeTruthy()
    expect(calls.at(-1)!.body.values).toMatchObject({ subject_id: 1 })
    expect(screen.getByRole('button', { name: C.otherDate })).toBeTruthy()
    fireEvent.click(await screen.findByRole('button', { name: /15\.1/ }))
    await screen.findByText(C.ask.duration)
    expect(calls.at(-1)!.body.values.date).toBe('2030-01-15')
    fireEvent.click(screen.getByRole('button', { name: C.skip }))
    const card = await screen.findByTestId('assistant-summary-card')
    expect(calls.at(-1)!.body.skipped).toEqual(['duration'])
    expect(card.textContent).toContain('לקויות למידה')
    expect(card.textContent).toContain(C.free)
    expect(card.textContent).toContain('09:00 (ברירת מחדל)') // דילגו על השעה
    expect(card.textContent).toContain(C.none) // משך שלא נבחר
    fireEvent.click(screen.getByRole('button', { name: C.openForm }))
    await waitFor(() => expect(where()).toContain('/events/new|'))
    expect(where()).toContain('"group":"specialization:3"')
    expect(where()).toContain('|scroll')
    expect(calls.some((c) => c.path === '/events')).toBe(false)
    expect(calls.filter((c) => c.path === '/assistant')).toHaveLength(1)
    expect(localStorage.length + sessionStorage.length).toBe(0)
  })

  it('תשובה כתובה נשלחת לשרת כתשובה לשאלה, לא ל-AI', async () => {
    const calls = flow()
    await ask('לקבוע מבחן')
    await screen.findByText(C.ask.subject)
    type('לקויות')
    await screen.findByText(C.auto(C.fields.group, 'חינוך מיוחד'))
    expect(calls.at(-1)).toEqual({ path: '/assistant/event-step', body: { values: V1, skipped: [], answer: { field: 'subject', text: 'לקויות' } } })
    expect(calls.filter((c) => c.path === '/assistant')).toHaveLength(1)
  })

  it('אין התאמה: שואלת שוב', async () => {
    setup({
      '/assistant': json(CREATE),
      '/assistant/event-step': [
        json(stepOut(V1, { ask: ask_('subject', 'subject_id', [{ value: 1, label: 'לקויות למידה' }]) })),
        json(stepOut(V1, { ask: ask_('subject', 'subject_id', [{ value: 1, label: 'לקויות למידה' }], false, 'no_match') })),
      ],
    })
    await ask('לקבוע מבחן')
    await screen.findByText(C.ask.subject)
    type('אסטרונומיה')
    expect(await screen.findByText(C.noMatch)).toBeTruthy()
    expect(screen.getAllByText(C.ask.subject)).toHaveLength(2)
  })

  it('"לשנות משהו": בוחרים פרט וחוזרים לשאלה שלו', async () => {
    const calls = setup({
      '/assistant': json(CREATE),
      '/assistant/event-step': [
        json(stepOut(V3, { summary: SUMMARY })),
        json(stepOut(V2, { ask: ask_('date', 'date', [{ value: '2030-01-20', label: null }]) })),
      ],
    })
    await ask('לקבוע מבחן')
    await screen.findByTestId('assistant-summary-card')
    fireEvent.click(screen.getByRole('button', { name: C.change }))
    fireEvent.click(screen.getByRole('button', { name: C.fields.date }))
    expect(await screen.findByText(C.ask.date)).toBeTruthy()
    expect(calls.at(-1)!.body).toEqual({ values: V3, skipped: [], change: 'date' })
  })

  it('התנגשות בסיכום: מה ההתנגשות, מי צריכה לאשר, הסבר על שעה ומשך ותאריכים אחרים', async () => {
    const check = { status: 'clash', findings: [{ title: 'מבחן בהלכה', date: '2030-01-15', label: 'מבחן נוסף באותו יום', clash: true }],
      approvers: ['ברכה שרייבר'], own_clash: false, alternatives: ['2030-01-20'], same_day_hint: true, exceptional_day: false }
    setup({ '/assistant': json(CREATE), '/assistant/event-step': json(stepOut(V3, { summary: { ...SUMMARY, check } })) })
    await ask('לקבוע מבחן')
    const card = await screen.findByTestId('assistant-check')
    expect(card.textContent).toContain(C.clash)
    expect(card.textContent).toContain('מבחן בהלכה')
    expect(card.textContent).toContain(C.approvers(['ברכה שרייבר']))
    expect(card.textContent).toContain(C.sameDayHint)
    expect(screen.getByRole('button', { name: /20\.1/ })).toBeTruthy()
  })

  it('"התחילי מחדש": חוזרת לפתיחה, והמשפט הבא שוב ל-AI', async () => {
    const calls = setup({
      '/assistant': json(CREATE),
      '/assistant/event-step': json(stepOut(V1, { ask: ask_('subject', 'subject_id', [{ value: 1, label: 'לקויות למידה' }]) })),
    })
    await ask('לקבוע מבחן')
    await screen.findByText(C.ask.subject)
    fireEvent.click(screen.getByRole('button', { name: C.restart }))
    expect(screen.queryByText(C.ask.subject)).toBeNull()
    expect(screen.getByText(HELLO)).toBeTruthy()
    type('לקבוע מבחן')
    await waitFor(() => expect(calls.filter((c) => c.path === '/assistant')).toHaveLength(2))
  })

  it('סגירת החלונית מוחקת את השיחה', async () => {
    setup({
      '/assistant': json(CREATE),
      '/assistant/event-step': json(stepOut(V1, { ask: ask_('subject', 'subject_id', [{ value: 1, label: 'לקויות למידה' }]) })),
    })
    await ask('לקבוע מבחן')
    await screen.findByText(C.ask.subject)
    fireEvent.click(screen.getByRole('button', { name: A.close }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await openBox()
    expect(screen.queryByText(C.ask.subject)).toBeNull()
  })
})

describe('עוזרת חכמה: תשובה בצורה לא צפויה לא מפילה את האתר', () => {
  it('סיכום חסר (למשל שרת בגרסה אחרת): "העוזרת לא זמינה כרגע", ושאר הדף נשאר', async () => {
    const quiet = vi.spyOn(console, 'error').mockImplementation(() => {})
    // check בלי findings: הכרטיס נופל בעיבוד, והגבול של העוזרת תופס
    const summary = { ...SUMMARY, check: { status: 'clash' } }
    setup({ '/assistant': json(CREATE), '/assistant/event-step': json(stepOut(V3, { summary })) })
    await ask('לקבוע מבחן')
    expect(await screen.findByText(A.unavailable)).toBeTruthy()
    expect(where()).toBe('/home|||')
    expect(screen.getByRole('button', { name: A.open })).toBeTruthy()
    quiet.mockRestore()
  })

  it('צעד בלי שאלה ובלי סיכום: הודעה, בלי קריסה', async () => {
    setup({ '/assistant': json(CREATE), '/assistant/event-step': json({ values: V1 }) })
    await ask('לקבוע מבחן')
    expect(await screen.findByText(A.unavailable)).toBeTruthy()
    expect(screen.getByTestId('assistant-chat')).toBeTruthy()
  })

  it('תשובה בלי choices ו-ask_nid (שרת ישן): ההודעה מוצגת כרגיל', async () => {
    setup({ '/assistant': json({ action: 'none', link: null, prefill: null, filled: [], missing: [], message: 'הודעה מהשרת' }) })
    await ask('משהו')
    expect(await screen.findByText('הודעה מהשרת')).toBeTruthy()
  })

  it('state ישן אחרי ריענון (בלי filled): שורת הסיכום לא מפילה את הדף', () => {
    const quiet = vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.stubGlobal('fetch', vi.fn(async () => json({})))
    render(
      <MemoryRouter initialEntries={[{ pathname: '/events/new', state: { assistantSummary: { message: 'ישן' } } }]}>
        <AssistantSummary />
        <Routes><Route path="*" element={<Where />} /></Routes>
      </MemoryRouter>,
    )
    expect(where()).toContain('/events/new|')
    quiet.mockRestore()
  })
})

describe('עוזרת חכמה בדפדפן אמיתי', () => {
  it('scrollIntoView שמחזירה Promise (Chrome/Edge חדשים), ב-StrictMode: החלונית נפתחת בלי ליפול', async () => {
    const proto = Element.prototype as any
    const had = 'scrollIntoView' in proto
    const orig = proto.scrollIntoView
    proto.scrollIntoView = () => Promise.resolve()
    const errors = vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.stubGlobal('fetch', vi.fn(async (url: string) => json(String(url).endsWith('/health') ? HEALTH : { message: HELLO })))
    try {
      render(<StrictMode><MemoryRouter><AssistantBox /></MemoryRouter></StrictMode>)
      fireEvent.click(await screen.findByRole('button', { name: A.open }))
      expect(await screen.findByText(HELLO)).toBeTruthy()
      expect(screen.queryByText(A.unavailable)).toBeNull()
      expect(errors).not.toHaveBeenCalled()
    } finally {
      errors.mockRestore()
      if (had) proto.scrollIntoView = orig
      else delete proto.scrollIntoView
    }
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

  it('navState: ערכי אירוע רק ביצירת אירוע; startValues בלי חיפוש', () => {
    const r = { ...CREATE, prefill: { type: 'internal_exam' } } as any
    expect(navState(r).assistantEvent).toEqual({ type: 'internal_exam' })
    expect(navState({ ...r, action: 'navigate', link: '/board', prefill: null }).assistantEvent).toBeUndefined()
    expect(startValues({ type: 'trip', search: 'x' })).toEqual({ type: 'trip' })
  })
})
