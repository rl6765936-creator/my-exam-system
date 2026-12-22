// עוזרת חכמה לצוות (אפיון §8.9, החלטה 1740): כפתור בסרגל העליון שפותח חלונית שיחה.
// משפט הפתיחה מהשרת (GET /api/assistant/hello). המשפט הראשון עובר ל-AI (POST /api/assistant); אחר כך – בלי AI:
// יצירת אירוע שואלת רק מה שחסר (POST /api/assistant/event-step), חיפוש תלמידה עם כמה תוצאות – בחירה, וחובות בלי
// ת"ז – שאלה על הת"ז. השיחה נשמרת רק כאן, בזיכרון: סגירת החלונית מוחקת אותה. העוזרת לא שומרת דבר: "פתחי את
// הטופס" מעבירה לטופס האירוע עם הערכים, והשמירה – בטופס, בלחיצה של המשתמשת ועם כל הבדיקות הרגילות.
import { Component, useEffect, useId, useRef, useState, type ErrorInfo, type FormEvent, type ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { API, ApiError, api, post } from '../api'
import {
  navState, startValues, type AssistantReply, type AssistantState, type EventStep, type EventValues, type StepField, type StepOption,
} from '../assistant'
import { dayName, short } from '../dates'
import { durationText, emptyEventForm } from '../eventForm'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'
import { Modal } from '../ui'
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

/** הכפתור בסרגל העליון, והחלונית. */
export default function AssistantBox() {
  const [open, setOpen] = useState(false)
  const enabled = useAssistantEnabled()
  if (!enabled) return null
  return (
    <>
      <button type="button" className="as-trigger" onClick={() => setOpen(true)} aria-haspopup="dialog" title={A.openHint}>
        <SparkIcon />
        <span className="as-trigger-text">{A.open}</span>
      </button>
      {open && (
        <AssistantGuard fallback={<Modal title={A.title} onClose={() => setOpen(false)} className="as-modal"><p className="note bad">{A.unavailable}</p></Modal>}>
          <AssistantDialog onClose={() => setOpen(false)} />
        </AssistantGuard>
      )}
    </>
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

export function AssistantDialog({ onClose }: { onClose: () => void }) {
  const nav = useNavigate()
  const hintId = useId()
  const [hello, setHello] = useState('')
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [stage, setStage] = useState<Stage>({ kind: 'free' })
  const [text, setText] = useState('')
  const [otherDate, setOtherDate] = useState<string | null>(null) // "תאריך אחר": התאריך שנבחר בבורר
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

  const restart = () => {
    setMsgs(hello ? [{ from: 'bot', text: hello }] : [])
    setStage({ kind: 'free' })
    setText('')
    setOtherDate(null)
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
    const lines = (s.auto ?? []).map((a) => C.auto(fieldLabel(a.field), a.label))
    const q = s.ask
    if (q) {
      if (q.reason === 'no_match') lines.push(C.noMatch)
      if (q.reason === 'past') lines.push(C.pastDate)
      if (q.reason === 'not_school_day' && q.reason_text) lines.push(q.reason_text)
      if (q.field === 'date' && !q.options.length) lines.push(C.noFreeDay)
      else if (!q.options.length && !['title', 'time', 'duration'].includes(q.field)) lines.push(C.ask[q.field], C.noOptions)
      else lines.push(C.ask[q.field])
    } else lines.push(C.summaryIntro)
    bot(...lines)
    setStage({ kind: 'event', step: s })
  }

  const current = stage.kind === 'event' ? stage.step : null
  const values = current?.values ?? {}
  const skipped = current?.skipped ?? []

  const reply = (r: AssistantReply) => {
    if (r.action === 'create_event') {
      if (r.missing?.length) bot(C.notFound(r.missing))
      return step(startValues(r.prefill), [])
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
      return step(values, skipped, { answer: { field: current.ask.field, text: t } })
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
    return step({ ...values, [key]: value }, skipped)
  }

  const skip = (field: StepField) => {
    say({ from: 'me', text: C.skipped })
    return step(values, [...skipped, field])
  }

  const change = (field: StepField) => {
    say({ from: 'me', text: fieldLabel(field) })
    return step(values, skipped.filter((f) => f !== field), { change: field })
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

  return (
    <Modal title={A.title} onClose={onClose} className="as-modal">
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
            {ask.options.map((o) => (
              <button key={String(o.value)} type="button" className="as-option" disabled={busy}
                onClick={() => choose(ask.key, o.value, optionText(ask.field, o))}>{optionText(ask.field, o)}</button>
            ))}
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
          <textarea ref={input} className="as-input" autoFocus value={text} maxLength={MAX} rows={2}
            aria-label={stage.kind === 'nid' ? C.nidLabel : A.label}
            aria-describedby={`${hintId}-privacy ${hintId}-count ${hintId}`}
            placeholder={stage.kind === 'free' ? A.placeholder : C.answerPlaceholder} onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); e.currentTarget.form?.requestSubmit() } }} />
          <div className="as-under">
            <p id={`${hintId}-privacy`} className="as-privacy">{A.privacy}</p>
            <span id={`${hintId}-count`} className="as-count faint" data-testid="assistant-count">{A.chars(text.length, MAX)}</span>
          </div>
          <p id={hintId} className="as-hint faint">{A.hint}</p>
          <div className="row">
            <button type="submit" className="st-btn st-btn-primary" disabled={busy || !text.trim()}>{busy ? A.sending : A.send}</button>
            <button type="button" className="st-btn" onClick={restart}>{C.restart}</button>
          </div>
        </form>
      )}
      {!showInput && (
        <div className="row"><button type="button" className="st-btn" onClick={restart}>{C.restart}</button></div>
      )}
    </Modal>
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
