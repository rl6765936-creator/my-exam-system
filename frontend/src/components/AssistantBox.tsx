// עוזרת חכמה לצוות (אפיון §8.9, החלטה 1740): כפתור בסרגל העליון שפותח תיבה למשפט חופשי.
// השרת (POST /api/assistant) מחזיר לאן לעבור ומה למלא, רק מה שמותר למשתמשת. כאן רק מעבירים לדף, עם הערכים
// ב-state של הניווט. השמירה עצמה – בדף שנפתח, בלחיצה של המשתמשת ועם כל הבדיקות הרגילות.
import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { API, ApiError, post } from '../api'
import { assistantExamples, navState, type AssistantReply, type AssistantState } from '../assistant'
import { useAuth } from '../auth'
import { T } from '../texts'
import { Modal } from '../ui'
import '../assistant.css'

const A = T.assistant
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
      {open && <AssistantDialog onClose={() => setOpen(false)} />}
    </>
  )
}

export function AssistantDialog({ onClose }: { onClose: () => void }) {
  const nav = useNavigate()
  const hintId = useId()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const examples = assistantExamples(useAuth()?.me ?? null)
  const input = useRef<HTMLTextAreaElement>(null)

  // דוגמה: ממלאת את התיבה בלבד. השליחה – בלחיצה של המשתמשת
  const pickExample = (ex: string) => {
    setText(ex)
    input.current?.focus()
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const t = text.trim()
    if (!t || busy) return
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const r = await post<AssistantReply>('/assistant', { text: t })
      if (r.link) {
        onClose()
        nav(r.link, { state: navState(r) })
        return
      }
      setMessage(r.message)
    } catch (x) {
      // הרשאה, משפט ארוך מדי או יותר מדי בקשות: ההודעה מהשרת. שירות ה-AI לא זמין (503) או כל תקלה אחרת:
      // "העוזרת לא זמינה כרגע", והמערכת ממשיכה לעבוד כרגיל
      setError(x instanceof ApiError && SERVER_MESSAGE.includes(x.status) ? x.message : A.unavailable)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={A.title} onClose={onClose} className="as-modal">
      <form onSubmit={submit} className="as-form">
        <textarea ref={input} className="as-input" autoFocus value={text} maxLength={MAX} rows={2} aria-label={A.label}
          aria-describedby={`${hintId}-privacy ${hintId}-count ${hintId}`} placeholder={A.placeholder} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); e.currentTarget.form?.requestSubmit() } }} />
        <div className="as-under">
          <p id={`${hintId}-privacy`} className="as-privacy">{A.privacy}</p>
          <span id={`${hintId}-count`} className="as-count faint" data-testid="assistant-count">{A.chars(text.length, MAX)}</span>
        </div>
        {examples.length > 0 && (
          <div className="as-examples" role="group" aria-label={A.examplesLabel} data-testid="assistant-examples">
            {examples.map((ex) => (
              <button key={ex} type="button" className="as-example" onClick={() => pickExample(ex)}>{ex}</button>
            ))}
          </div>
        )}
        <p id={hintId} className="as-hint faint">{A.hint}</p>
        <div className="row">
          <button type="submit" className="st-btn st-btn-primary" disabled={busy || !text.trim()}>{busy ? A.sending : A.send}</button>
        </div>
        <div role="status" aria-live="polite" className="as-status">
          {error && <p className="note bad">{error}</p>}
          {message && <p className="note plain">{message}</p>}
        </div>
      </form>
    </Modal>
  )
}

/** שורת הסיכום מעל הדף שהעוזרת פתחה: מה מולא ומה לא נמצא. נעלמת במעבר לדף אחר. */
export function AssistantSummary() {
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
