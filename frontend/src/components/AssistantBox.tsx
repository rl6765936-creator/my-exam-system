// עוזרת חכמה לצוות (אפיון §8.9, החלטות 1740–1741): כפתור עגול צף בפינה השמאלית התחתונה, שפותח חלונית שיחה צמודה
// אליו (לא מודאלית: הדף נשאר זמין, לחיצה נוספת על הכפתור סוגרת, Escape סוגר והפוקוס חוזר לכפתור).
// משפט הפתיחה מהשרת (GET /api/assistant/hello). המשפט הראשון עובר ל-AI (POST /api/assistant); אחר כך – בלי AI:
// יצירת אירוע שואלת רק מה שחסר (POST /api/assistant/event-step), חיפוש תלמידה עם כמה תוצאות – בחירה, וחובות בלי
// ת"ז – שאלה על הת"ז. השיחה נשמרת רק כאן, בזיכרון: סגירת החלונית מוחקת אותה. העוזרת לא שומרת דבר: "פתחי את
// הטופס" מעבירה לטופס האירוע עם הערכים, והשמירה – בטופס, בלחיצה של המשתמשת ועם כל הבדיקות הרגילות.
import { Component, useEffect, useId, useRef, useState, type ErrorInfo, type FormEvent, type ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { API, ApiError, api, post } from '../api'
import {
  navState, saidToSend, startValues, type AssistantReply, type AssistantState, type EventStep, type EventValues, type Said,
  type StepField, type StepOption,
} from '../assistant'
import { dayName, short } from '../dates'
import { durationText, emptyEventForm } from '../eventForm'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'
import { DateInput } from './HDate'
import '../assistant.css'

const A = T.assistant
const C = A.chat
const MAX = 200 // כמו MAX_TEXT בשרת (ארוך יותר – 400)
const SERVER_MESSAGE = [400, 403, 429]

/** האם להציג את העוזרת: השדה assistant_enabled ב-/health. ב-staging/production עם ספק הדמה – false.
 *  עד שהתשובה מגיעה, או אם השרת לא ענה – הכפתור לא מוצג. */
function useAssistantEnabled() {
  const [enabled, setEnabled] = useState(false)
  useEffect(() => {
    let alive = true
    fetch(`${API}/health`)
      .then(async (r) => (r.ok ? (await r.json())?.assistant_enabled === true : false))
      .catch(() => false)
      .then((on) => alive && setEnabled(on))
    return () => {
      alive = false
    }
  }, [])
  return enabled
}

function SparkIcon() {
  return (
    <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="square" aria-hidden>
      <path d="M12 3v5M12 16v5M3 12h5M16 12h5M6 6l3 3M15 15l3 3M18 6l-3 3M9 15l-3 3" />
    </svg>
  )
}

/** שגיאה בעוזרת (למשל תשובה בצורה לא צפויה מהשרת) לא מפילה את כל האתר: במקומה מוצג fallback. */
export class AssistantGuard extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  componentDidCatch(error: unknown, info: ErrorInfo) {
    // השגיאה המלאה (הודעה, מחסנית ורכיבים) לקונסול, כדי שאפשר יהיה לראות מה נפל
    console.error('העוזרת נפלה בתצוגה:', error, info.componentStack)
  }
  render() {
    return this.state.failed ? this.props.fallback : this.props.children
  }
}

/** פרצוף רובוט ידידותי: ראש מעוגל, שתי עיניים, חיוך ואנטנה. */
function RobotIcon() {
  return (
    <svg className="as-robot" width="34" height="34" viewBox="0 0 34 34" aria-hidden="true" focusable="false">
      <line x1="17" y1="3" x2="17" y2="8" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      <circle cx="17" cy="3" r="2" fill="currentColor" />
      <rect x="6" y="8" width="22" height="19" rx="6" fill="#fff" stroke="currentColor" strokeWidth="2" />
      <circle cx="13" cy="16" r="2.4" fill="currentColor" />
      <circle cx="21" cy="16" r="2.4" fill="currentColor" />
      <path d="M12.5 21.5 Q17 24.5 21.5 21.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      <rect x="3" y="14" width="3" height="6" rx="1.5" fill="currentColor" />
      <rect x="28" y="14" width="3" height="6" rx="1.5" fill="currentColor" />
    </svg>
  )
}

/** הכפתור הצף, התווית לידו, והחלונית הצמודה. */
export default function AssistantBox() {
  const [open, setOpen] = useState(false)
  const enabled = useAssistantEnabled()
  const fab = useRef<HTMLButtonElement>(null)
  const panelId = useId()
  if (!enabled) return null
  // סגירה (X, Escape, לחיצה על הכפתור או מעבר לדף): הפוקוס חוזר לכפתור
  const close = () => {
    setOpen(false)
    fab.current?.focus()
  }
  return (
    <div className="as-dock no-print" data-testid="assistant-dock"
      onKeyDown={(e) => { if (e.key === 'Escape' && open) { e.stopPropagation(); close() } }}>
      <button ref={fab} type="button" className="as-fab" aria-label={A.open} aria-haspopup="dialog" aria-expanded={open}
        aria-controls={open ? panelId : undefined} onClick={() => (open ? close() : setOpen(true))}>
        <RobotIcon />
      </button>
      <span className="as-fab-label" aria-hidden="true">{A.open}</span>
      {open && (
        <AssistantGuard fallback={<Panel id={panelId} onClose={close}><p className="note bad as-pad">{A.unavailable}</p></Panel>}>
          <AssistantDialog id={panelId} onClose={close} />
        </AssistantGuard>
      )}
    </div>
  )
}

/** החלונית הצמודה לכפתור: כותרת כהה (תגית AI ו"העוזרת"; בצד השני "התחילי מחדש" וסגירה), ומתחתיה השיחה. לא מודאלית. */
function Panel({ id, onClose, onRestart, children }: { id: string; onClose: () => void; onRestart?: () => void; children: ReactNode }) {
  const titleId = useId()
  return (
    <section id={id} className="as-panel" role="dialog" aria-labelledby={titleId} data-testid="assistant-panel">
      <header className="as-head">
        <span className="as-ai" aria-hidden="true">{A.ai}</span>
        <h2 id={titleId} className="as-title">{A.open}</h2>
        {onRestart && (
          <button type="button" className="as-icon-btn as-restart" aria-label={C.restart} title={C.restart} onClick={onRestart}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
              <path d="M4 12a8 8 0 1 0 2.4-5.7" />
              <path d="M4 4v4.5h4.5" />
            </svg>
          </button>
        )}
        <button type="button" className="as-icon-btn as-close" aria-label={A.close} onClick={onClose}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" aria-hidden="true" focusable="false">
            <path d="M6 6l12 12M18 6L6 18" />
          </svg>
        </button>
      </header>
      {children}
    </section>
  )
}

type Msg = { from: 'me' | 'bot'; text: string }
// באיזה שלב השיחה: משפט חופשי (ל-AI), שיחה על אירוע, בחירת תלמידה, או ת"ז לבדיקת חובות
type Stage =
  | { kind: 'free' }
  | { kind: 'event'; step: EventStep; changing?: boolean }
  | { kind: 'choices'; reply: AssistantReply }
  | { kind: 'nid' }

const dateText = (d: string) => `יום ${dayName(d)}, ${short(d)}`
const hoursText = (h: number) => durationText(Math.round(h * 60)) || ''
const fieldLabel = (f: string) => C.fields[f] || f

/** הטקסט של אפשרות: שם מהשרת, ותאריך / משך לפי הערך. */
function optionText(field: string, o: StepOption): string {
  if (o.label) return o.label
  if (field === 'date') return dateText(String(o.value))
  if (field === 'duration') return hoursText(Number(o.value))
  return String(o.value)
}

/** ערך בשורת הסיכום. */
function itemText(field: string, v: string | number | null | undefined): string {
  const empty = v === null || v === undefined || v === ''
  if (empty && field === 'time') return C.defaultTime(emptyEventForm().time) // כמו בטופס (והבדיקה בשרת, FORM_TIME)
  if (empty) return C.none
  if (field === 'date') return dateText(String(v))
  if (field === 'duration') return hoursText(Number(v))
  return String(v)
}

/** מספר ארוך (ת"ז) בבועה של המשתמשת – מוסתר, כמו בשאר המסכים. */
const maskDigits = (s: string) => s.replace(/\d{5,}/g, (m) => maskNationalId(m))

/** said לבקשה הבאה: רק אם יש בו משהו (אחרת השדה לא נשלח). */
const withSaid = (s: Said | null | undefined) => {
  const said = saidToSend(s)
  return said ? { said } : {}
}

export function AssistantDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const nav = useNavigate()
  const [hello, setHello] = useState('')
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [stage, setStage] = useState<Stage>({ kind: 'free' })
  const [text, setText] = useState('')
  const [otherDate, setOtherDate] = useState<string | null>(null) // "תאריך אחר": התאריך שנבחר בבורר
  const [showAll, setShowAll] = useState(false) // "אחרת": כל האפשרויות במקום הקרובות בלבד
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const end = useRef<HTMLDivElement>(null)

  const say = (...add: Msg[]) => setMsgs((m) => [...m, ...add])
  const bot = (...lines: string[]) => say(...lines.filter(Boolean).map((t) => ({ from: 'bot' as const, text: t })))

  useEffect(() => {
    let alive = true
    api<{ message: string }>('/assistant/hello')
      .then((r) => r.message)
      .catch(() => C.helloFallback)
      .then((m) => {
        if (!alive) return
        setHello(m)
        setMsgs([{ from: 'bot', text: m }])
      })
    return () => {
      alive = false
    }
  }, [])
  // בסוגריים מסולסלים: בדפדפנים חדשים scrollIntoView מחזירה Promise, ו-useEffect שמחזיר משהו שאינו פונקציה
  // נופל ב-StrictMode ("destroy is not a function")
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'nearest' })
  }, [msgs, stage])
  // תיבת הכתיבה גדלה עם הטקסט: שורה אחת עד 3 (min-height / max-height ב-assistant.css), ואחר כך גלילה
  useEffect(() => {
    const el = input.current
    if (!el) return
    el.style.height = ''
    el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px` // + המסגרת
  }, [text])

  const restart = () => {
    setMsgs(hello ? [{ from: 'bot', text: hello }] : [])
    setStage({ kind: 'free' })
    setText('')
    setOtherDate(null)
    setShowAll(false)
    setError('')
    input.current?.focus()
  }

  const go = (link: string, state: AssistantState) => {
    onClose()
    nav(link, { state })
  }

  /** קריאה לשרת: הרשאה, משפט ארוך או יותר מדי בקשות – ההודעה מהשרת; כל תקלה אחרת – "העוזרת לא זמינה כרגע". */
  const call = async <R,>(fn: () => Promise<R>): Promise<R | null> => {
    setBusy(true)
    setError('')
    try {
      return await fn()
    } catch (x) {
      setError(x instanceof ApiError && SERVER_MESSAGE.includes(x.status) ? x.message : A.unavailable)
      return null
    } finally {
      setBusy(false)
    }
  }

  /** צעד בשיחה על אירוע: השרת בודק את הערכים ומחזיר את השאלה הבאה או את הסיכום. */
  const step = async (values: EventValues, skipped: string[], extra: Record<string, unknown> = {}) => {
    const s = await call(() => post<EventStep>('/assistant/event-step', { values, skipped, ...extra }))
    if (!s) return
    if (!s.ask && !s.summary?.items) return setError(A.unavailable) // תשובה בצורה לא צפויה: לא ממשיכים
    setOtherDate(null)
    setShowAll(false)
    // מולא לבד: מהתאמה קרובה למה שנכתב ("כתבת X, ומילאתי Y"), או כי זו האפשרות היחידה
    const lines = (s.auto ?? []).map((a) => (a.said ? C.autoSaid(a.said, fieldLabel(a.field), a.label ?? '') : C.auto(fieldLabel(a.field), a.label)))
    const q = s.ask
    if (q) {
      if (q.reason === 'no_match') lines.push(q.said ? C.saidNoMatch(q.said) : C.noMatch)
      if (q.reason === 'past') lines.push(C.pastDate)
      if (q.reason === 'not_school_day' && q.reason_text) lines.push(q.reason_text)
      if (q.reason === 'ambiguous' && q.said) lines.push(C.whichOne(q.said)) // רק האפשרויות הקרובות, ו"אחרת"
      else if (q.field === 'date' && !q.options.length) lines.push(C.noFreeDay)
      else if (!q.options.length && !['title', 'time', 'duration'].includes(q.field)) lines.push(C.ask[q.field], C.noOptions)
      else lines.push(C.ask[q.field])
    } else lines.push(C.summaryIntro)
    bot(...lines)
    setStage({ kind: 'event', step: s })
  }

  const current = stage.kind === 'event' ? stage.step : null
  const values = current?.values ?? {}
  const skipped = current?.skipped ?? []
  const said = withSaid(current?.said) // מה שנכתב ועוד לא הותאם – חוזר לשרת בכל צעד

  const reply = (r: AssistantReply) => {
    if (r.action === 'create_event') {
      const near = (r.near ?? []).map((n) => C.autoSaid(n.said, fieldLabel(n.field), n.label))
      bot(...near, r.missing?.length ? C.notFound(r.missing) : '')
      return step(startValues(r.prefill), [], withSaid(r.said))
    }
    if (r.choices?.length) {
      bot(r.message)
      setStage({ kind: 'choices', reply: r })
    } else if (r.ask_nid) {
      bot(r.message, C.askNid)
      setStage({ kind: 'nid' })
    } else if (r.link) go(r.link, navState(r))
    else bot(r.message)
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const t = text.trim()
    if (!t || busy) return
    setText('')
    say({ from: 'me', text: stage.kind === 'nid' ? maskNationalId(t) : maskDigits(t) })
    if (stage.kind === 'event' && current?.ask) {
      return step(values, skipped, { answer: { field: current.ask.field, text: t }, ...said })
    }
    const r = await call(() => (stage.kind === 'nid'
      ? post<AssistantReply>('/assistant/student-debts', { national_id: t })
      : post<AssistantReply>('/assistant', { text: t })))
    if (!r) return
    try {
      await reply(r)
    } catch {
      setError(A.unavailable) // תשובה בצורה לא צפויה מהשרת
    }
  }

  const choose = (key: string, value: string | number, label: string) => {
    say({ from: 'me', text: label })
    return step({ ...values, [key]: value }, skipped, said)
  }

  const skip = (field: StepField) => {
    say({ from: 'me', text: C.skipped })
    return step(values, [...skipped, field], said)
  }

  const change = (field: StepField) => {
    say({ from: 'me', text: fieldLabel(field) })
    return step(values, skipped.filter((f) => f !== field), { change: field, ...said })
  }

  const openForm = () => {
    const s = current?.summary
    if (!s) return
    go('/events/new', {
      assistantEvent: s.prefill,
      assistantSummary: { message: C.formOpened, filled: s.items.filter((i) => i.value !== null).map((i) => fieldLabel(i.field)), missing: [] },
      assistantScroll: true,
    })
  }

  const ask = current?.ask
  const summary = current?.summary
  const showInput = stage.kind !== 'choices' && !summary
  // כמה התאמות קרובות: רק הן, ו"אחרת" מחליפה לכל הרשימה
  const near = ask?.reason === 'ambiguous' && (ask.all_options?.length ?? 0) > 0
  const options = ask ? (near && showAll ? ask.all_options! : ask.options) : []

  return (
    <Panel id={id} onClose={onClose} onRestart={restart}>
      <div className="as-chat" role="log" aria-live="polite" data-testid="assistant-chat">
        {msgs.map((m, i) => (
          <p key={i} className={'as-msg as-' + m.from}>
            <span className="sr-only">{m.from === 'me' ? C.me : C.bot}: </span>{m.text}
          </p>
        ))}

        {stage.kind === 'choices' && (
          <div className="as-options" role="group" aria-label={C.pick}>
            {stage.reply.choices.map((c) => (
              <button key={c.search} type="button" className="as-option" disabled={busy}
                onClick={() => go(stage.reply.link || '/', {
                  prefill: c.search, assistantSummary: { message: C.openedStudent(c.label), filled: [C.student], missing: [] },
                })}>
                {c.label}{c.sub && <small className="faint"> · {c.sub}</small>}
              </button>
            ))}
          </div>
        )}

        {ask && (
          <div className="as-options" role="group" aria-label={C.ask[ask.field]}>
            {options.map((o) => (
              <button key={String(o.value)} type="button" className="as-option" disabled={busy}
                onClick={() => choose(ask.key, o.value, optionText(ask.field, o))}>{optionText(ask.field, o)}</button>
            ))}
            {near && !showAll && (
              <button type="button" className="as-option" disabled={busy} onClick={() => setShowAll(true)}>{C.otherOption}</button>
            )}
            {ask.field === 'date' && otherDate === null && (
              <button type="button" className="as-option" disabled={busy} onClick={() => setOtherDate('')}>{C.otherDate}</button>
            )}
            {ask.optional && <button type="button" className="as-option as-skip" disabled={busy} onClick={() => skip(ask.field)}>{C.skip}</button>}
          </div>
        )}
        {ask?.field === 'date' && otherDate !== null && (
          <div className="row as-other-date">
            <DateInput aria-label={C.otherDateLabel} value={otherDate} onChange={(e) => setOtherDate(e.target.value)} />
            <button type="button" className="st-btn st-btn-sm" disabled={busy || !otherDate}
              onClick={() => choose('date', otherDate, dateText(otherDate))}>{C.pick}</button>
          </div>
        )}

        {summary && <SummaryCard step={current!} changing={stage.kind === 'event' && !!stage.changing} busy={busy}
          onOpen={openForm} onChange={() => stage.kind === 'event' && setStage({ ...stage, changing: true })}
          onPickField={change} onPickDate={(d) => choose('date', d, dateText(d))} />}
        <div ref={end} />
      </div>

      <div role="status" aria-live="polite" className="as-status">
        {error && <p className="note bad">{error}</p>}
      </div>

      {showInput && (
        <form onSubmit={submit} className="as-form">
          <textarea ref={input} className="as-input" autoFocus value={text} maxLength={MAX} rows={1}
            aria-label={stage.kind === 'nid' ? C.nidLabel : A.label}
            placeholder={A.placeholder} onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); e.currentTarget.form?.requestSubmit() } }} />
          <button type="submit" className="as-send" disabled={busy || !text.trim()}>{busy ? A.sending : A.send}</button>
        </form>
      )}
    </Panel>
  )
}

/** כרטיס הסיכום: הפרטים, תוצאת בדיקת ההתנגשויות (בלי שמירה), "פתחי את הטופס" ו"לשנות משהו". */
function SummaryCard({ step, changing, busy, onOpen, onChange, onPickField, onPickDate }: {
  step: EventStep; changing: boolean; busy: boolean; onOpen: () => void; onChange: () => void
  onPickField: (f: StepField) => void; onPickDate: (d: string) => void
}) {
  const s = step.summary!
  const c = s.check
  return (
    <section className="as-card" aria-label={C.summaryTitle} data-testid="assistant-summary-card">
      <h3 className="as-card-h">{C.summaryTitle}</h3>
      <dl className="as-items">
        {s.items.map((i) => (
          <div key={i.field}><dt>{fieldLabel(i.field)}</dt><dd>{itemText(i.field, i.value)}</dd></div>
        ))}
      </dl>
      <div className="as-check" data-testid="assistant-check">
        {!c && <p>{C.checkUnavailable}</p>}
        {c?.status === 'free' && <p className="as-free">{C.free}</p>}
        {c && c.status !== 'free' && (
          <>
            <p className="as-bad">{c.status === 'clash' ? C.clash : C.load}</p>
            <ul>
              {c.findings.map((f, i) => <li key={i}>{[f.title, f.date && short(f.date), f.label].filter(Boolean).join(' · ')}</li>)}
            </ul>
            {c.approvers.length > 0 && <p>{C.approvers(c.approvers)}</p>}
            {c.own_clash && c.approvers.length === 0 && <p>{C.ownClash}</p>}
          </>
        )}
        {c?.same_day_hint && <p>{C.sameDayHint}</p>}
        {c?.exceptional_day && <p>{C.exceptional}</p>}
        {c && c.alternatives.length > 0 && (
          <div className="as-options" role="group" aria-label={C.alternatives}>
            <span>{C.alternatives}</span>
            {c.alternatives.map((d) => (
              <button key={d} type="button" className="as-option" disabled={busy} onClick={() => onPickDate(d)}>{dateText(d)}</button>
            ))}
          </div>
        )}
      </div>
      {changing ? (
        <div className="as-options" role="group" aria-label={C.whatToChange}>
          <span>{C.whatToChange}</span>
          {s.changeable.map((f) => (
            <button key={f} type="button" className="as-option" disabled={busy} onClick={() => onPickField(f)}>{fieldLabel(f)}</button>
          ))}
        </div>
      ) : (
        <div className="row">
          <button type="button" className="st-btn st-btn-primary" disabled={busy} onClick={onOpen}>{C.openForm}</button>
          <button type="button" className="st-btn" disabled={busy} onClick={onChange}>{C.change}</button>
        </div>
      )}
    </section>
  )
}

/** שורת הסיכום מעל הדף שהעוזרת פתחה: מה מולא ומה לא נמצא. נעלמת במעבר לדף אחר. */
export function AssistantSummary() {
  return <AssistantGuard fallback={null}><SummaryBanner /></AssistantGuard>
}

function SummaryBanner() {
  const loc = useLocation()
  const s = (loc.state as AssistantState | null)?.assistantSummary
  const [hidden, setHidden] = useState<string | null>(null)
  useEffect(() => setHidden(null), [loc.key])
  if (!s || hidden === loc.key) return null
  return (
    <div className="banner as-summary" role="status" data-testid="assistant-summary">
      <SparkIcon />
      <div className="grow">
        <b>{A.summaryTitle}:</b> {s.message}
        <div className="as-summary-lines">
          <span>{s.filled.length ? A.filled(s.filled) : A.nothingFilled}</span>
          {s.missing.length > 0 && <span className="as-missing">{A.missing(s.missing)}</span>}
        </div>
      </div>
      <button type="button" className="x" aria-label={A.dismiss} onClick={() => setHidden(loc.key)}>×</button>
    </div>
  )
}
